import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import os

# Create output directory for ML plots
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(script_dir)
output_dir = os.path.join(project_root, 'ml_plots')
os.makedirs(output_dir, exist_ok=True)

sns.set_theme(style="whitegrid", palette="muted")

# 1. MAE Comparison Across Protocols (SET_A)
protocols = ['Cold Start', 'Global Mean', 'Persistence', 'Personalized (K=3)']
mae_values = [1.025, 0.989, 0.515, 1.260]

plt.figure(figsize=(8, 6))
sns.barplot(x=protocols, y=mae_values, palette='viridis')
plt.title('Mean Absolute Error (MAE) by Evaluation Protocol (LOSO)', fontsize=14)
plt.ylabel('MAE (Lower is Better)', fontsize=12)
plt.ylim(0, 1.5)
for i, v in enumerate(mae_values):
    plt.text(i, v + 0.05, f"{v:.3f}", ha='center', fontweight='bold')
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '1_mae_comparison.png'), dpi=300)
plt.close()

# 2. Alert Metrics (Strain >= 4.0) - Precision, Recall, F1
alert_data = pd.DataFrame({
    'Protocol': ['Cold Start', 'K=3', 'K=5', 'Cold Start', 'K=3', 'K=5', 'Cold Start', 'K=3', 'K=5'],
    'Metric': ['Precision', 'Precision', 'Precision', 'Recall', 'Recall', 'Recall', 'F1 Score', 'F1 Score', 'F1 Score'],
    'Score': [0.0, 0.281, 0.5, 0.0, 0.25, 0.03, 0.0, 0.265, 0.057]
})

plt.figure(figsize=(10, 6))
sns.barplot(x='Protocol', y='Score', hue='Metric', data=alert_data, palette='Set2')
plt.title('High Strain (≥4.0) Detection Performance', fontsize=14)
plt.ylabel('Score (0 to 1)', fontsize=12)
plt.ylim(0, 0.6)
plt.legend(title='Metric')
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '2_alert_metrics.png'), dpi=300)
plt.close()

# 3. Impact of Auto-Regressive AR(1) Prior
ar_protocols = ['Physiological Only\(Cold Start)', 'AR(1) Only', 'Hybrid AR(1) + Physio']
ar_mae = [1.025, 0.598, 0.620]

plt.figure(figsize=(8, 6))
sns.barplot(x=ar_protocols, y=ar_mae, palette='coolwarm')
plt.title('Impact of Auto-Regressive (AR1) History on Prediction Error', fontsize=14)
plt.ylabel('MAE (Lower is Better)', fontsize=12)
plt.ylim(0, 1.2)
for i, v in enumerate(ar_mae):
    plt.text(i, v + 0.02, str(v), ha='center', fontweight='bold')
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '3_ar1_impact.png'), dpi=300)
plt.close()

print(f"ML evaluation plots generated successfully in '{output_dir}' directory.")
