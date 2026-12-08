"""
CHORDS USB Data Acquisition Script - This script supports detecting, connecting to, and reading data from
supported development boards via USB. It handles device identification, serial communication,
data packet parsing, and streaming management. The system supports multiple microcontroller
boards with different sampling rates and channel configurations.
"""

# Importing necessary libraries
import serial
import time
import re
import numpy as np
import serial.tools.list_ports
import sys
import signal
import threading

class Chords_USB:
    """
    A class to interface with microcontroller development hardware for data acquisition.
    This class handles communication with various supported microcontroller boards, data streaming, and packet parsing. It provides methods for hardware detection, connection, and data acquisition.
    Attributes:
        SYNC_BYTE1 (int): First synchronization byte for packet identification
        SYNC_BYTE2 (int): Second synchronization byte for packet identification
        END_BYTE (int): End byte marking the end of a packet
        HEADER_LENGTH (int): Length of the packet header (sync bytes + counter)
        supported_boards (dict): Dictionary of supported boards with their specifications
        ser (serial.Serial): Serial connection object
        buffer (bytearray): Buffer for incoming data
        retry_limit (int): Maximum connection retries
        packet_length (int): Expected packet length for current board
        num_channels (int): Number of channels for current board
        data (numpy.ndarray): Array for storing channel data
        board (str): Detected board name
        streaming_active (bool): Streaming state flag
    """
    # Packet protocol constants
    SYNC_BYTE1 = 0xc7   # First synchronization byte
    SYNC_BYTE2 = 0x7c   # Second synchronization byte
    END_BYTE = 0x01     # End of packet marker
    HEADER_LENGTH = 3   # Length of packet header (sync bytes + counter)

    # Supported boards with their sampling rate and Number of Channels
    supported_boards = {
        "UNO-R3": {"sampling_rate": 250, "Num_channels": 6, "resolution": 10},
        "UNO-CLONE": {"sampling_rate": 250, "Num_channels": 6, "resolution": 10},
        "GENUINO-UNO": {"sampling_rate": 250, "Num_channels": 6, "resolution": 10},
        "UNO-R4": {"sampling_rate": 500, "Num_channels": 6, "resolution": 14},
        "RPI-PICO-RP2040": {"sampling_rate": 500, "Num_channels": 3, "resolution": 12},
        "NANO-CLONE": {"sampling_rate": 250, "Num_channels": 8, "resolution": 10},
        "NANO-CLASSIC": {"sampling_rate": 250, "Num_channels": 8, "resolution": 10},
        "STM32F4-BLACK-PILL": {"sampling_rate": 500, "Num_channels": 8, "resolution": 12},
        "STM32G4-CORE-BOARD": {"sampling_rate": 500, "Num_channels": 16, "resolution": 12},
        "MEGA-2560-R3": {"sampling_rate": 250, "Num_channels": 16, "resolution": 10},
        "MEGA-2560-CLONE": {"sampling_rate": 250, "Num_channels": 16, "resolution": 10},
        "GIGA-R1": {"sampling_rate": 500, "Num_channels": 6, "resolution": 16},
        "NPG-LITE": {"sampling_rate": 500, "Num_channels": 3, "resolution": 12},
        "ESP32-C3": {"sampling_rate": 500, "Num_channels": 1, "resolution": 12},
        "ESP32C3": {"sampling_rate": 500, "Num_channels": 1, "resolution": 12},
    }

    _NUMERIC_LINE_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[\s,;]+[+-]?\d+(?:\.\d+)?)*$")

    @classmethod
    def parse_plain_text_line(cls, line):
        """Parse a plain-text/CSV serial line into a list of floats, or None if invalid."""
        if not line:
            return None
        stripped = line.strip().rstrip(",;")
        if not stripped or not cls._NUMERIC_LINE_RE.match(stripped):
            return None
        try:
            return [float(tok) for tok in re.split(r"[\s,;]+", stripped) if tok]
        except ValueError:
            return None

    def __init__(self):
        """
        Initialize the Chords_USB client and sets up serial connection attributes, data buffer, and installs signal handler for clean exit on interrupt signals.
        """
        self.ser = None               # Serial connection object
        self.buffer = bytearray()     # Buffer for incoming data
        self.retry_limit = 4          # Maximum connection retries
        self.packet_length = None     # Expected packet length for current board
        self.num_channels = None      # Number of data channels for current board
        self.data = None              # Numpy array for storing channel data
        self.board = ""               # Detected board name
        self.stream_format = "chords_binary"  # "chords_binary" or "plain_text"
        self.sampling_rate = 500      # Active sampling rate in Hz
        self.resolution = 14          # Active ADC resolution in bits
        self.streaming_active = False # Streaming state flag
        self.last_counter = None      # Last Arduino packet counter byte (0-255, for drop detection)

        # Only install signal handler in the main thread
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGINT, self.signal_handler)

    def _detect_plain_text_stream(self):
        """Check if incoming serial bytes represent a plain-text/CSV numeric EMG stream."""
        sample_bytes = self.ser.read(max(getattr(self.ser, "in_waiting", 0), 128))
        if not sample_bytes:
            return None
        if bytes([self.SYNC_BYTE1, self.SYNC_BYTE2]) in sample_bytes:
            return None
        text = sample_bytes.decode("utf-8", errors="ignore")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        # Drop potentially truncated first/last fragments when >2 lines exist
        candidate_lines = lines[1:-1] if len(lines) >= 4 else lines
        valid_rows = []
        for ln in candidate_lines:
            parsed = self.parse_plain_text_line(ln)
            if parsed is not None:
                valid_rows.append(parsed)
        if len(valid_rows) >= 2:
            # Use median/most common column count across valid lines
            col_counts = [len(r) for r in valid_rows]
            return max(set(col_counts), key=col_counts.count)
        return None

    def connect_hardware(self, port, baudrate, timeout=1):
        """
        Attempt to connect to hardware at the specified port and baudrate.
        Supports both Chords binary packet boards (e.g. UNO-R4) and plain-text/CSV
        serial boards (e.g. ESP32-C3).
        """
        try:
            try:
                self.ser = serial.Serial()
                self.ser.port = port
                self.ser.baudrate = baudrate
                self.ser.timeout = timeout
                self.ser.dtr = False
                self.ser.rts = False
                self.ser.open()
            except TypeError:
                self.ser = serial.Serial(port, baudrate=baudrate, timeout=timeout)
            retry_counter = 0
            response = None

            while retry_counter < self.retry_limit:   # Try to identify the board with retries
                try:
                    self.ser.write(b'WHORU\n')        # Send identification command
                except Exception:
                    pass
                try:
                    response = self.ser.readline().strip().decode(errors='ignore')
                except UnicodeDecodeError:
                    response = None

                if response in self.supported_boards:  # Board identified successfully
                    self.board = response
                    board_cfg = self.supported_boards[self.board]
                    self.num_channels = board_cfg["Num_channels"]
                    self.sampling_rate = board_cfg["sampling_rate"]
                    self.resolution = board_cfg.get("resolution", 12)
                    if self.board in ("ESP32-C3", "ESP32C3"):
                        # Check whether this ESP32-C3 firmware streams plain text or binary
                        plain_cols = self._detect_plain_text_stream()
                        if plain_cols:
                            self.stream_format = "plain_text"
                            self.num_channels = plain_cols
                        else:
                            self.stream_format = "chords_binary"
                    else:
                        self.stream_format = "chords_binary"
                    self.packet_length = (2 * self.num_channels) + self.HEADER_LENGTH + 1
                    self.data = np.zeros((self.num_channels, 2000))
                    print(f"{self.board} detected at {port} with baudrate {baudrate} ({self.stream_format}, {self.num_channels} ch)")
                    return True

                # If WHORU response was already a numeric line (plain-text ESP32-C3 streaming without WHORU)
                if self.parse_plain_text_line(response) is not None:
                    plain_cols = self._detect_plain_text_stream() or len(self.parse_plain_text_line(response))
                    self.board = "ESP32-C3"
                    self.stream_format = "plain_text"
                    self.num_channels = plain_cols
                    self.sampling_rate = self.supported_boards["ESP32-C3"]["sampling_rate"]
                    self.resolution = self.supported_boards["ESP32-C3"]["resolution"]
                    self.packet_length = 0
                    self.data = np.zeros((self.num_channels, 2000))
                    print(f"ESP32-C3 (plain-text) detected at {port} with baudrate {baudrate} ({self.num_channels} ch)")
                    return True

                retry_counter += 1

            # Fallback probe for active plain-text/CSV ESP32-C3 stream
            plain_cols = self._detect_plain_text_stream()
            if plain_cols:
                self.board = "ESP32-C3"
                self.stream_format = "plain_text"
                self.num_channels = plain_cols
                self.sampling_rate = self.supported_boards["ESP32-C3"]["sampling_rate"]
                self.resolution = self.supported_boards["ESP32-C3"]["resolution"]
                self.packet_length = 0
                self.data = np.zeros((self.num_channels, 2000))
                print(f"ESP32-C3 (plain-text) detected at {port} with baudrate {baudrate} ({self.num_channels} ch)")
                return True

            # Connection failed after retries
            self.ser.close()
        except Exception as e:
            print(f"Connection Error: {e}")
        return False

    def detect_hardware(self, timeout=1):
        """
        Automatically detect and connect to supported hardware.        
        Scans available serial ports and tries common baud rates to find a supported CHORDS USB device.
        Args:
            timeout (float, optional): Serial timeout in seconds. Defaults to 1.
        Returns:
            bool: True if hardware was detected and connected, False otherwise
        """
        baudrates = [230400, 115200]                # Common baud rates to try with
        ports = serial.tools.list_ports.comports()  # Get list of available serial ports

        # Try all ports and baud rates
        for port in ports:
            for baud in baudrates:
                print(f"Trying {port.device} at {baud}...")
                if self.connect_hardware(port.device, baud, timeout):
                    return True

        print("Unable to detect supported hardware.")
        return False

    def send_command(self, command):
        """
        Send a command to the connected hardware.
        Args:
            command (str): Command to send (e.g., 'START', 'STOP')
        Returns:
            str: Response from hardware if available, None otherwise
        Note: Flushes input/output buffers before sending command to ensure clean communication
        """
        if self.ser and self.ser.is_open:
            self.ser.flushInput()   # Clear buffers to avoid stale data
            self.ser.flushOutput()  # Clear buffers to avoid stale data
            self.ser.write(f"{command}\n".encode())   # Send command with newline terminator
            time.sleep(0.1)         # Small delay to allow hardware response
            response = self.ser.readline().decode('utf-8', errors='ignore').strip()   # Read and decode response
            return response
        return None

    def read_data(self):
        """
        Read and process incoming data from the serial connection. Parses packets, validates them, and stores channel data in the data buffer.
        serial.SerialException raised: If serial port is disconnected or no data received
        """
        try:
            # Read available data or wait for at least 1 byte
            raw_data = self.ser.read(self.ser.in_waiting or 1)
            if raw_data == b'':
                raise serial.SerialException("Serial port disconnected or No data received.")
            self.buffer.extend(raw_data)

            # Process complete packets in the buffer
            if self.stream_format == "plain_text":
                while b'\n' in self.buffer:
                    nl_idx = self.buffer.find(b'\n')
                    raw_line = bytes(self.buffer[:nl_idx]).decode('utf-8', errors='ignore')
                    del self.buffer[:nl_idx + 1]
                    parsed = self.parse_plain_text_line(raw_line)
                    if parsed is None:
                        continue
                    # Fit parsed values to expected channel count
                    if len(parsed) >= self.num_channels:
                        channel_data = parsed[:self.num_channels]
                    else:
                        channel_data = parsed + [0.0] * (self.num_channels - len(parsed))
                    self.data = np.roll(self.data, -1, axis=1)
                    self.data[:, -1] = channel_data
            else:
                while len(self.buffer) >= self.packet_length:
                    sync_index = self.buffer.find(bytes([self.SYNC_BYTE1, self.SYNC_BYTE2]))   # Find synchronization bytes in buffer
                    if sync_index == -1:
                        self.buffer.clear()    # No sync found, clear buffer
                        continue

                    # Check if we have a complete packet
                    if len(self.buffer) >= sync_index + self.packet_length:
                        packet = self.buffer[sync_index:sync_index + self.packet_length]
                        # Validate packet structure
                        if (packet[0] == self.SYNC_BYTE1 and packet[1] == self.SYNC_BYTE2 and packet[-1] == self.END_BYTE):
                            self.last_counter = packet[2]     # Arduino's rolling counter (0-255)
                            channel_data = []    # Extract channel data

                            for ch in range(self.num_channels):
                                # Combine high and low bytes for each channel
                                high_byte = packet[2 * ch + self.HEADER_LENGTH]
                                low_byte = packet[2 * ch + self.HEADER_LENGTH + 1]
                                value = (high_byte << 8) | low_byte
                                channel_data.append(float(value))

                            self.data = np.roll(self.data, -1, axis=1)    # Update data buffer (rolling window)
                            self.data[:, -1] = channel_data
                            del self.buffer[:sync_index + self.packet_length]    # Remove processed packet from buffer
                        else:
                            del self.buffer[:sync_index + 1]    # Invalid packet, skip the first sync byte
        except serial.SerialException:
            self.cleanup()

    def start_streaming(self):
        """
        Start continuous data streaming from the hardware by sending the 'START' command and enters a loop to continuously read and process incoming data until stopped or interrupted.
        """
        self.send_command('START')
        self.streaming_active = True
        try:
            while self.streaming_active:
                self.read_data()
        except KeyboardInterrupt:
            print("KeyboardInterrupt received.")
            self.cleanup()

    def stop_streaming(self):
        """
        Stop data streaming by sending 'STOP' Command to the hardware and sets the streaming flag to False.
        """
        self.streaming_active = False
        self.send_command('STOP')
        
    def cleanup(self):
        """
        Clean up resources and ensure proper shutdown.It stops streaming, closes serial connection, and handles any cleanup errors.
        """
        self.stop_streaming()
        try:
            if self.ser and self.ser.is_open:
                self.ser.close()
        except Exception as e:
            print(f"Error during cleanup: {e}")

    def signal_handler(self, sig, frame):
        """
        Signal handler for interrupt signals (Ctrl+C).It ensures clean shutdown when the program is interrupted.
        """
        print("\nInterrupt received, shutting down...")
        self.cleanup()
        sys.exit(0)

    def start_timer(self):
        """
        Start the timer for packet counting and logging.
        """
        global start_time, last_ten_minute_time, total_packet_count, cumulative_packet_count
        current_time = time.time()
        self.start_time = current_time            # Session start time
        self.last_ten_minute_time = current_time  # 10-minute interval start time
        self.total_packet_count = 0               # Counter for packets in current second
        self.cumulative_packet_count = 0          # Counter for all packets

    def log_one_second_data(self):
        """
        Log data for one second intervals and displays: Number of packets received in the last second, Number of missing samples (if any)
        """
        global total_packet_count, samples_per_second, missing_samples
        self.samples_per_second = total_packet_count
        print(f"Data count for the last second: {total_packet_count} samples, "f"Missing samples: {missing_samples}")
        self.total_packet_count = 0  # Reset for next interval

    def log_ten_minute_data(self):
        """
        Log data for 10-minute intervals and displays: Total packets received, Actual sampling rate, Drift from expected rate
        """
        global cumulative_packet_count, last_ten_minute_time, supported_boards, board
        print(f"Total data count after 10 minutes: {self.cumulative_packet_count}")
        sampling_rate = self.cumulative_packet_count / (10 * 60)    # Calculate actual sampling rate
        print(f"Sampling rate: {sampling_rate:.2f} samples/second")
        expected_sampling_rate = self.supported_boards[board]["sampling_rate"]
        drift = ((sampling_rate - expected_sampling_rate) / expected_sampling_rate) * 3600    # Calculate drift from expected rate
        print(f"Drift: {drift:.2f} seconds/hour")
        
        # Reset counters
        self.cumulative_packet_count = 0
        self.last_ten_minute_time = time.time()

if __name__ == "__main__":
    client = Chords_USB()     # Create and run the USB client
    client.detect_hardware()  # Detect and connect to hardware
    client.start_streaming()  # Start streaming data