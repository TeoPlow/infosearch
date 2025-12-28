#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <string.h>

struct ZipfTerm {
    char* word;
    int frequency;
};

int compare_terms(const void* a, const void* b) {
    struct ZipfTerm* t1 = (struct ZipfTerm*)a;
    struct ZipfTerm* t2 = (struct ZipfTerm*)b;
    return t2->frequency - t1->frequency;
}

void analyze_zipf(struct ZipfTerm* terms, int count) {
    if (count < 2) return;

    qsort(terms, count, sizeof(struct ZipfTerm), compare_terms);

    printf("\n=== Анализ Закона Ципфа ===\n");
    printf("Топ-10 самых частых слов:\n");
    for (int i = 0; i < 10 && i < count; i++) {
        printf("%d. %s (%d)\n", i + 1, terms[i].word, terms[i].frequency);
    }

    double sum_log_r = 0, sum_log_f = 0, sum_log_r_log_f = 0, sum_log_r2 = 0;
    int n = (count < 100) ? count : 100;

    for (int i = 1; i <= n; i++) {
        double log_r = log((double)i);
        double log_f = log((double)terms[i-1].frequency);
        
        sum_log_r += log_r;
        sum_log_f += log_f;
        sum_log_r_log_f += log_r * log_f;
        sum_log_r2 += log_r * log_r;
    }
    
    double denominator = n * sum_log_r2 - sum_log_r * sum_log_r;
    if (denominator > 0) {
        double b = (n * sum_log_r_log_f - sum_log_r * sum_log_f) / denominator;
        double a = (sum_log_f - b * sum_log_r) / n;
        
        double s = -b;
        double C = exp(a);
        
        printf("\nПараметры Ципфа (по топ-%d):\n", n);
        printf("s = %.4f (идеально ~1.0)\n", s);
        printf("C = %.4f\n", C);
    }

    FILE* f = fopen("zipf_data.csv", "w");
    if (f) {
        fprintf(f, "rank,frequency,word\n");
        for (int i = 0; i < count; i++) {
            fprintf(f, "%d,%d,%s\n", i + 1, terms[i].frequency, terms[i].word);
        }
        fclose(f);
        printf("Данные для графика сохранены в zipf_data.csv\n");
    }
    printf("===========================\n\n");
}
