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

# Data from loso_report_hybrid.md
data = {
    'Protocol': [
        'Cold Start', 'Global Mean', 'Persistence', 'Personalized K=3', 'Personalized K=5',
        'Cold Start', 'Global Mean', 'Persistence', 'Personalized K=3', 'Personalized K=5'
    ],
    'Feature Set': [
        'SET_B', 'SET_B', 'SET_B', 'SET_B', 'SET_B',
        'SET_C', 'SET_C', 'SET_C', 'SET_C', 'SET_C'
    ],
    'MAE': [
        1.070, 1.030, 0.427, 1.167, 1.119,
        1.043, 1.030, 0.427, 1.081, 1.078
    ]
}
df = pd.DataFrame(data)

plt.figure(figsize=(10, 6))
sns.barplot(x='Protocol', y='MAE', hue='Feature Set', data=df, palette='Set2')
plt.title('Hybrid Mock Dataset: MAE Comparison (SET_B vs SET_C)', fontsize=14)
plt.ylabel('Mean Absolute Error (Lower is Better)', fontsize=12)
plt.ylim(0, 1.4)
plt.legend(title='Feature Set')
plt.tight_layout()

# Add value labels
ax = plt.gca()
for p in ax.patches:
    ax.annotate(f"{p.get_height():.3f}", (p.get_x() + p.get_width() / 2., p.get_height()),
                ha='center', va='center', xytext=(0, 5), textcoords='offset points', fontweight='bold', fontsize=9)

plt.savefig(os.path.join(output_dir, '4_hybrid_mae_comparison.png'), dpi=300)
plt.close()

print(f"Hybrid ML evaluation plots generated successfully in '{output_dir}' directory.")
