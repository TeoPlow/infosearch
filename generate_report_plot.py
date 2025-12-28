import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

def plot_zipf():
    try:
        df = pd.read_csv('zipf_data.csv', encoding='utf-8', encoding_errors='ignore', on_bad_lines='skip')
        
        df_head = df.head(5000) 
        
        ranks = df_head['rank']
        freqs = df_head['frequency']
        
        plt.figure(figsize=(10, 6))

        plt.loglog(ranks, freqs, marker='.', linestyle='none', markersize=2, label='Экспериментальные данные')
        
        C = freqs.iloc[0]
        theoretical_zipf = [C / r for r in ranks]
        
        plt.loglog(ranks, theoretical_zipf, 'r--', label='Теоретический закон (s=1)')
        
        plt.title('Распределение частот слов (Log-Log шкала)')
        plt.xlabel('Ранг (log)')
        plt.ylabel('Частота (log)')
        plt.grid(True, which="both", ls="-", alpha=0.2)
        plt.legend()
        
        output_path = 'zipf_plot_report.png'
        plt.savefig(output_path, dpi=300)
        print(f"График сохранен в {output_path}")
        
    except Exception as e:
        print(f"Ошибка при построении графика: {e}")

if __name__ == "__main__":
    plot_zipf()
