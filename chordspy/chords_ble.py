"""
This script scans and connects to supported BLE devices (TRAPEZIUS_EMG,
TensionBudget-ESP32C3, NPG-Lite), reads batched data packets at 500 Hz,
unpacks channels, and tracks connection health.
"""

import argparse
import asyncio
import json
from pathlib import Path
import sys
import threading
import time
from bleak import BleakClient, BleakScanner


class Chords_BLE:
    """
    Handle BLE GATT communication with:
      - TRAPEZIUS_EMG / raw 2-ch ESP32-C3 (4B/sample little-endian int16, e.g. 20B = 5 samples)
      - TensionBudget-ESP32C3 (5B/sample big-endian int16 + 1B counter, 50B = 10 samples)
      - NPG-Lite (7B/sample big-endian int16 + 1B counter, 70B = 10 samples)
    """

    DEVICE_NAME_PREFIXES = ("NPG", "TENSIONBUDGET", "TB-ESP32", "ESP32", "TRAPEZIUS", "TB-")
    DEVICE_NAME_PREFIX = "NPG"
    SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
    DATA_CHAR_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
    CONTROL_CHAR_UUID = "0000ff01-0000-1000-8000-00805f9b34fb"
    CACHE_PATH = Path.home() / ".tensionbudget_ble_cache.json"

    # Default packet parameters (auto-adapts on first notification)
    NUM_CHANNELS = 2
    SINGLE_SAMPLE_LEN = (NUM_CHANNELS * 2) + 1
    BLOCK_COUNT = 10
    NEW_PACKET_LEN = SINGLE_SAMPLE_LEN * BLOCK_COUNT

    def __init__(self, num_channels=None, sample_callback=None):
        self.num_channels = num_channels
        self.sample_callback = sample_callback
        self.prev_unrolled_counter = None
        self.samples_received = 0
        self.start_time = None
        self.total_missing_samples = 0
        self.last_received_time = None
        self.DATA_TIMEOUT = 5.0
        self.client = None
        self.monitor_task = None
        self.print_rate_task = None
        self.running = False
        self.loop = None
        self.connection_event = threading.Event()
        self.stop_event = threading.Event()
        self.last_sample = None
        self.data_available = False
        self.packet_format = None  # "chords_be_counter" or "raw_le_no_counter"
        self.last_error = None

    @classmethod
    def is_supported_device(cls, device, adv_data=None) -> bool:
        name = (getattr(device, "name", None) or "").upper()
        if not name and adv_data is not None:
            name = (getattr(adv_data, "local_name", None) or "").upper()
        if any(name.startswith(p) for p in cls.DEVICE_NAME_PREFIXES):
            return True

        uuids = []
        if adv_data is not None:
            if getattr(adv_data, "service_uuids", None):
                uuids.extend(u.lower() for u in adv_data.service_uuids)
        else:
            metadata = getattr(device, "metadata", None) or {}
            if metadata.get("uuids"):
                uuids.extend(u.lower() for u in metadata["uuids"])
        return cls.SERVICE_UUID.lower() in uuids

    @classmethod
    async def scan_devices(cls, timeout=5.0):
        """Scan for compatible TRAPEZIUS_EMG, ESP32-C3, or NPG BLE devices."""
        print("Scanning for BLE devices...")
        try:
            discovered = await BleakScanner.discover(timeout=timeout, return_adv=True)
            filtered = [
                dev for dev, adv in discovered.values()
                if cls.is_supported_device(dev, adv_data=adv)
            ]
        except TypeError:
            # Fallback if a mock/older scanner doesn't accept return_adv=True
            devices = await BleakScanner.discover(timeout=timeout)
            filtered = [d for d in devices if cls.is_supported_device(d)]

        if not filtered:
            print("No compatible BLE devices found.")
            return []
        return filtered

    @classmethod
    def scan_devices_sync(cls, timeout=5.0):
        """
        Thread-safe synchronous wrapper for `scan_devices`.
        Runs BleakScanner on a clean worker thread so Windows GUI threads
        (PyQt5 STA COM apartment) do not hit WinRT callback errors.
        """
        result = {"devices": [], "error": None}

        def _worker():
            try:
                result["devices"] = asyncio.run(cls.scan_devices(timeout=timeout))
            except Exception as exc:
                result["error"] = exc

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t.join()
        if result["error"] is not None:
            raise result["error"]
        return result["devices"]

    @classmethod
    def save_last_device(cls, address: str, name: str | None = None):
        """Persist last successfully connected BLE address for next-day fallback."""
        try:
            cls.CACHE_PATH.write_text(
                json.dumps({"address": address, "name": name or "ESP32-C3"}, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass

    @classmethod
    def get_last_device(cls) -> dict | None:
        """Return cached {'address', 'name'} from last BLE connection, or None."""
        try:
            if cls.CACHE_PATH.exists():
                data = json.loads(cls.CACHE_PATH.read_text(encoding="utf-8"))
                if data.get("address"):
                    return data
        except Exception:
            pass
        return None

    def _infer_packet_layout(self, pkt_len: int):
        """
        Infer (packet_format, num_channels, stride_bytes) from notification length.
        - 50B / 5B  -> Chords 2-ch with 1B counter, big-endian int16
        - 70B / 7B  -> Chords 3-ch with 1B counter, big-endian int16
        - 20B / 4*k -> Raw 2-ch without counter, little-endian int16 (TRAPEZIUS_EMG)
        """
        if pkt_len in (50, 5):
            return ("chords_be_counter", 2, 5)
        if pkt_len in (70, 7):
            return ("chords_be_counter", 3, 7)
        if pkt_len % 4 == 0 and pkt_len >= 4:
            return ("raw_le_no_counter", 2, 4)
        for ch in (1, 4, 6):
            single_len = (ch * 2) + 1
            if pkt_len in (single_len * self.BLOCK_COUNT, single_len):
                return ("chords_be_counter", ch, single_len)
        return None

    def get_latest_sample(self):
        return self.last_sample

    def _emit_sample(self, channels: list[float], sample_counter: int | None):
        if self.start_time is None:
            self.start_time = time.time()
        self.last_received_time = time.time()
        self.last_sample = channels
        self.data_available = True
        self.samples_received += 1
        if self.sample_callback is not None:
            self.sample_callback(channels, sample_counter)

    def process_sample(self, sample_data: bytearray):
        """Process a single Chords sample frame: [counter(1B), ch0(2B BE), ...]."""
        expected_len = (self.num_channels * 2) + 1 if self.num_channels else len(sample_data)
        if len(sample_data) != expected_len or (len(sample_data) - 1) % 2 != 0:
            print("Unexpected sample length:", len(sample_data))
            return

        sample_counter = sample_data[0]
        if self.prev_unrolled_counter is None:
            self.prev_unrolled_counter = sample_counter
        else:
            last = self.prev_unrolled_counter % 256
            if sample_counter < last:
                current_unrolled = self.prev_unrolled_counter - last + sample_counter + 256
            else:
                current_unrolled = self.prev_unrolled_counter - last + sample_counter

            if current_unrolled != self.prev_unrolled_counter + 1:
                missing = current_unrolled - (self.prev_unrolled_counter + 1)
                print(f"Missing {missing} sample(s)")
                self.total_missing_samples += missing

            self.prev_unrolled_counter = current_unrolled

        channels = [
            float(int.from_bytes(sample_data[i:i + 2], byteorder="big", signed=True))
            for i in range(1, len(sample_data), 2)
        ]
        self._emit_sample(channels, sample_counter)

    def process_raw_le_sample(self, sample_data: bytearray):
        """Process a 4-byte raw 2-channel little-endian sample: [L_lo, L_hi, R_lo, R_hi]."""
        if len(sample_data) != 4:
            return
        left = float(int.from_bytes(sample_data[0:2], byteorder="little", signed=True))
        right = float(int.from_bytes(sample_data[2:4], byteorder="little", signed=True))
        self._emit_sample([left, right], None)

    def notification_handler(self, sender, data: bytearray):
        """Handle incoming BLE GATT notifications (batched or single-sample)."""
        try:
            pkt_len = len(data)
            layout = self._infer_packet_layout(pkt_len)
            if layout is None:
                print(f"Unexpected packet length: {pkt_len} bytes")
                return

            fmt, inferred_ch, stride = layout
            self.packet_format = fmt
            if self.num_channels != inferred_ch:
                self.num_channels = inferred_ch
                self.SINGLE_SAMPLE_LEN = stride
                self.NEW_PACKET_LEN = pkt_len

            if fmt == "raw_le_no_counter":
                for i in range(0, pkt_len, stride):
                    self.process_raw_le_sample(data[i:i + stride])
            else:
                for i in range(0, pkt_len, stride):
                    self.process_sample(data[i:i + stride])
        except Exception as e:
            print(f"Error processing BLE data: {e}")

    async def print_rate(self):
        while not self.stop_event.is_set():
            await asyncio.sleep(1)
            self.samples_received = 0

    async def monitor_connection(self):
        while not self.stop_event.is_set():
            if self.last_received_time and (time.time() - self.last_received_time) > self.DATA_TIMEOUT:
                print("\nData Interrupted (BLE timeout)")
                self.running = False
                break
            if self.client and not self.client.is_connected:
                print("\nData Interrupted (Bluetooth disconnected)")
                self.running = False
                break
            await asyncio.sleep(0.5)

    def _has_control_characteristic(self) -> bool:
        if not self.client or not getattr(self.client, "services", None):
            return False
        target = self.CONTROL_CHAR_UUID.lower()
        for svc in self.client.services:
            for ch in svc.characteristics:
                if ch.uuid.lower() == target:
                    return True
        return False

    async def async_connect(self, device_address):
        try:
            self.last_error = None
            print(f"Attempting to connect to {device_address}...")
            self.client = BleakClient(device_address, timeout=15.0)
            await self.client.connect()

            if not self.client.is_connected:
                self.last_error = "Failed to connect to BLE GATT server."
                print(self.last_error)
                return False

            print(f"Connected to {device_address}", flush=True)
            self.save_last_device(device_address, getattr(self.client, "name", None))
            self.connection_event.set()

            self.last_received_time = time.time()
            self.monitor_task = asyncio.create_task(self.monitor_connection())
            self.print_rate_task = asyncio.create_task(self.print_rate())

            await self.client.start_notify(self.DATA_CHAR_UUID, self.notification_handler)
            print("Subscribed to BLE data notifications")

            if self._has_control_characteristic():
                try:
                    await self.client.write_gatt_char(self.CONTROL_CHAR_UUID, b"START", response=False)
                    print("Sent START command")
                except Exception:
                    pass

            self.running = True
            while self.running and not self.stop_event.is_set():
                await asyncio.sleep(0.25)

            return True
        except Exception as e:
            self.last_error = str(e)
            print(f"BLE connection error: {self.last_error}")
            return False
        finally:
            await self.cleanup()

    async def cleanup(self):
        if self.monitor_task:
            self.monitor_task.cancel()
        if self.print_rate_task:
            self.print_rate_task.cancel()
        if self.client and self.client.is_connected:
            if self._has_control_characteristic():
                try:
                    await self.client.write_gatt_char(self.CONTROL_CHAR_UUID, b"STOP", response=False)
                except Exception:
                    pass
            try:
                await self.client.stop_notify(self.DATA_CHAR_UUID)
            except Exception:
                pass
            await self.client.disconnect()
        self.running = False
        self.connection_event.clear()

    def connect(self, device_address):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            return self.loop.run_until_complete(self.async_connect(device_address))
        except Exception as e:
            self.last_error = str(e)
            print(f"Error in connection: {self.last_error}")
            return False
        finally:
            try:
                if not self.loop.is_closed():
                    self.loop.close()
            except Exception:
                pass

    def stop(self):
        self.stop_event.set()
        self.running = False


def parse_args():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scan", action="store_true", help="Scan for devices")
    parser.add_argument("--connect", type=str, help="Connect to device address")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    client = Chords_BLE()

    try:
        if args.scan:
            devices = asyncio.run(Chords_BLE.scan_devices())
            for dev in devices:
                print(f"DEVICE:{dev.name}|{dev.address}")
        elif args.connect:
            client.connect(args.connect)
        else:
            print("Please specify --scan or --connect")
            sys.exit(1)
    except Exception as e:
        print(f"Error: {str(e)}")
        sys.exit(1)
