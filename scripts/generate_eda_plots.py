import pandas as pd
import matplotlib.pyplot as plt
import seaborn as sns
import os

# Create output directory for plots (one level up in the root)
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(script_dir)
output_dir = os.path.join(project_root, 'eda_plots')
os.makedirs(output_dir, exist_ok=True)

# Load the dataset
data_path = os.path.join(project_root, 'Supabase Snippet Untitled query.csv')
print(f"Loading data from {data_path}...")
df = pd.read_csv(data_path)

# Filter out test rows if any (e.g., 'FeatureTester')
df = df[df['user_name'] != 'FeatureTester']

print(f"Data loaded successfully. Shape: {df.shape}")

# Set visual style
sns.set_theme(style="whitegrid", palette="muted")

# 1. Distribution of Target Variable (Subjective Strain)
plt.figure(figsize=(8, 6))
sns.countplot(x='subjective_strain_cr10', data=df, color='cornflowerblue')
plt.title('Distribution of Subjective Strain Ratings (CR-10)', fontsize=14)
plt.xlabel('CR-10 Strain Rating', fontsize=12)
plt.ylabel('Frequency', fontsize=12)
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '1_strain_distribution.png'), dpi=300)
plt.close()

# 2. Correlation Matrix of Key Physiological Features vs Strain
key_features = [
    'composite_score', 
    'eindex_live_left', 'eindex_live_right',
    'gap_frequency_left', 'gap_frequency_right',
    'apdf_50_left', 'apdf_50_right',
    'fatigue_slope_left', 'fatigue_slope_right',
    'subjective_strain_cr10'
]
corr_df = df[key_features].corr()

plt.figure(figsize=(10, 8))
sns.heatmap(corr_df, annot=True, cmap='coolwarm', fmt=".2f", vmin=-1, vmax=1)
plt.title('Correlation Matrix: Physiological Markers vs Strain', fontsize=14)
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '2_correlation_matrix.png'), dpi=300)
plt.close()

# 3. Composite Score vs Subjective Strain (Boxplot)
plt.figure(figsize=(8, 6))
sns.boxplot(x='subjective_strain_cr10', y='composite_score', data=df, palette='Set2')
plt.title('Composite Score by Subjective Strain Level', fontsize=14)
plt.xlabel('CR-10 Strain Rating', fontsize=12)
plt.ylabel('Composite Ergonomic Score', fontsize=12)
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '3_composite_vs_strain.png'), dpi=300)
plt.close()

# 4. Fatigue Slope vs Subjective Strain (Scatter/Violin)
plt.figure(figsize=(8, 6))
sns.violinplot(x='subjective_strain_cr10', y='fatigue_slope_left', data=df, palette='magma')
plt.title('Left Trapezius Fatigue Slope by Strain Level', fontsize=14)
plt.xlabel('CR-10 Strain Rating', fontsize=12)
plt.ylabel('Fatigue Slope (Hz/min)', fontsize=12)
plt.axhline(0, color='red', linestyle='--', alpha=0.5, label='No Fatigue')
plt.legend()
plt.tight_layout()
plt.savefig(os.path.join(output_dir, '4_fatigue_vs_strain.png'), dpi=300)
plt.close()

print(f"EDA plots generated successfully in '{output_dir}' directory.")
