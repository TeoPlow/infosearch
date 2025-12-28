#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <time.h>
#include "4_stemmer_realization.cpp"
#include "3_tokenization.cpp"
#include "5_zipf_realization.cpp"


#define MAX_LINE_LENGTH 1000000
#define MAX_URL_LENGTH 2048
#define MAX_TERM_LENGTH 64
#define INITIAL_CAPACITY 10


struct IntVector {
    int* data;
    int size;
    int capacity;
};

void init_vector(struct IntVector* vec) {
    vec->size = 0;
    vec->capacity = INITIAL_CAPACITY;
    vec->data = (int*)malloc(vec->capacity * sizeof(int));
}

void push_back(struct IntVector* vec, int val) {
    if (vec->size == vec->capacity) {
        vec->capacity *= 2;
        vec->data = (int*)realloc(vec->data, vec->capacity * sizeof(int));
    }
    vec->data[vec->size++] = val;
}

void free_vector(struct IntVector* vec) {
    free(vec->data);
    vec->size = 0;
    vec->capacity = 0;
}

struct IndexEntry {
    char term[MAX_TERM_LENGTH];
    struct IntVector postings;
};

struct Dictionary {
    struct IndexEntry* entries;
    int size;
    int capacity;
};

void init_dictionary(struct Dictionary* dict) {
    dict->size = 0;
    dict->capacity = 1000;
    dict->entries = (struct IndexEntry*)malloc(dict->capacity * sizeof(struct IndexEntry));
}

int find_term_index(struct Dictionary* dict, const char* term) {
    int left = 0;
    int right = dict->size - 1;
    while (left <= right) {
        int mid = left + (right - left) / 2;
        int cmp = strcmp(dict->entries[mid].term, term);
        if (cmp == 0) return mid;
        if (cmp < 0) left = mid + 1;
        else right = mid - 1;
    }
    return -1;
}

#define HASH_TABLE_SIZE 100003

struct HashNode {
    char term[MAX_TERM_LENGTH];
    struct IntVector postings;
    int total_freq;
    struct HashNode* next;
};

struct HashNode* hashTable[HASH_TABLE_SIZE];

unsigned int hash_func(const char* str) {
    unsigned int hash = 5381;
    int c;
    while ((c = *str++))
        hash = ((hash << 5) + hash) + c;
    return hash % HASH_TABLE_SIZE;
}

struct HashNode* get_or_create_term(const char* term) {
    unsigned int idx = hash_func(term);
    struct HashNode* node = hashTable[idx];
    while (node) {
        if (strcmp(node->term, term) == 0) {
            return node;
        }
        node = node->next;
    }
    
    struct HashNode* new_node = (struct HashNode*)malloc(sizeof(struct HashNode));
    strncpy(new_node->term, term, MAX_TERM_LENGTH);
    new_node->term[MAX_TERM_LENGTH - 1] = '\0';
    init_vector(&new_node->postings);
    new_node->total_freq = 0;
    new_node->next = hashTable[idx];
    hashTable[idx] = new_node;
    return new_node;
}

struct DocEntry {
    int id;
    char* url;
};

struct DocStore {
    struct DocEntry* docs;
    int size;
    int capacity;
};

void init_doc_store(struct DocStore* store) {
    store->size = 0;
    store->capacity = 100;
    store->docs = (struct DocEntry*)malloc(store->capacity * sizeof(struct DocEntry));
}

void add_doc(struct DocStore* store, int id, const char* url) {
    if (store->size == store->capacity) {
        store->capacity *= 2;
        store->docs = (struct DocEntry*)realloc(store->docs, store->capacity * sizeof(struct DocEntry));
    }
    store->docs[store->size].id = id;
    store->docs[store->size].url = strdup(url);
    store->size++;
}

char* get_url(struct DocStore* store, int id) {
    if (id >= 0 && id < store->size) {
        return store->docs[id].url;
    }
    return NULL;
}


struct IntVector intersect_sorted(struct IntVector* a, struct IntVector* b) {
    struct IntVector res;
    init_vector(&res);
    int i = 0, j = 0;
    while (i < a->size && j < b->size) {
        if (a->data[i] == b->data[j]) {
            push_back(&res, a->data[i]);
            i++; j++;
        } else if (a->data[i] < b->data[j]) {
            i++;
        } else {
            j++;
        }
    }
    return res;
}

struct IntVector union_sorted(struct IntVector* a, struct IntVector* b) {
    struct IntVector res;
    init_vector(&res);
    int i = 0, j = 0;
    while (i < a->size && j < b->size) {
        if (a->data[i] == b->data[j]) {
            push_back(&res, a->data[i]);
            i++; j++;
        } else if (a->data[i] < b->data[j]) {
            push_back(&res, a->data[i]);
            i++;
        } else {
            push_back(&res, b->data[j]);
            j++;
        }
    }
    while (i < a->size) push_back(&res, a->data[i++]);
    while (j < b->size) push_back(&res, b->data[j++]);
    return res;
}

struct IntVector difference_sorted(struct IntVector* a, struct IntVector* b) {
    struct IntVector res;
    init_vector(&res);
    int i = 0, j = 0;
    while (i < a->size && j < b->size) {
        if (a->data[i] == b->data[j]) {
            i++; j++;
        } else if (a->data[i] < b->data[j]) {
            push_back(&res, a->data[i]);
            i++;
        } else {
            j++;
        }
    }
    while (i < a->size) push_back(&res, a->data[i++]);
    return res;
}

struct DocStore docStore;

void load_dataset(const char* filename) {
    FILE* f = fopen(filename, "r");
    if (!f) {
        perror("Failed to open dataset.txt");
        exit(1);
    }

    char* line = (char*)malloc(MAX_LINE_LENGTH);
    int docId = 0;

    printf("Загрузка индекса...\n");

    while (fgets(line, MAX_LINE_LENGTH, f)) {
        char* tab = strchr(line, '\t');
        if (!tab) continue;

        *tab = '\0';
        char* url = line;
        char* content = tab + 1;

        add_doc(&docStore, docId, url);

        char token_buf[256];
        int token_len = 0;
        
        for (int i = 0; content[i] != '\0'; i++) {
            unsigned char c = (unsigned char)content[i];
            if (is_token_char(c)) {
                if (token_len < 255) {
                    token_buf[token_len++] = to_lower((char)c);
                }
            } else {
                if (token_len > 0) {
                    token_buf[token_len] = '\0';
                    if (!is_stopword(token_buf)) {
                        char stemmed[256];
                        stem(token_buf, stemmed);
                        
                        struct HashNode* node = get_or_create_term(stemmed);
                        node->total_freq++;
                        if (node->postings.size == 0 || node->postings.data[node->postings.size - 1] != docId) {
                            push_back(&node->postings, docId);
                        }
                    }
                    token_len = 0;
                }
            }
        }
        if (token_len > 0) {
            token_buf[token_len] = '\0';
            if (!is_stopword(token_buf)) {
                char stemmed[256];
                stem(token_buf, stemmed);
                
                struct HashNode* node = get_or_create_term(stemmed);
                node->total_freq++;
                if (node->postings.size == 0 || node->postings.data[node->postings.size - 1] != docId) {
                    push_back(&node->postings, docId);
                }
            }
        }
        
        docId++;
    }
    free(line);
    fclose(f);
    printf("Индекс загружен. %d документов.\n", docStore.size);

    int total_terms = 0;
    for(int i=0; i<HASH_TABLE_SIZE; i++) {
        struct HashNode* node = hashTable[i];
        while(node) {
            total_terms++;
            node = node->next;
        }
    }
    
    struct ZipfTerm* terms = (struct ZipfTerm*)malloc(total_terms * sizeof(struct ZipfTerm));
    int idx = 0;
    for(int i=0; i<HASH_TABLE_SIZE; i++) {
        struct HashNode* node = hashTable[i];
        while(node) {
            terms[idx].word = node->term;
            terms[idx].frequency = node->total_freq;
            idx++;
            node = node->next;
        }
    }
    
    analyze_zipf(terms, total_terms);
    free(terms);
}


struct Stack {
    char* items[100];
    int top;
};
void push(struct Stack* s, char* val) { s->items[++s->top] = val; }
char* pop(struct Stack* s) { return s->items[s->top--]; }
char* peek(struct Stack* s) { return (s->top >= 0) ? s->items[s->top] : NULL; }
int is_empty(struct Stack* s) { return s->top == -1; }

int precedence(const char* op) {
    if (strcmp(op, "NOT") == 0) return 3;
    if (strcmp(op, "AND") == 0) return 2;
    if (strcmp(op, "OR") == 0) return 1;
    return 0;
}

int is_op(const char* s) {
    return (strcmp(s, "AND") == 0 || strcmp(s, "OR") == 0 || strcmp(s, "NOT") == 0);
}

struct IntVector execute_query(const char* query) {
    char q_copy[1024];
    strncpy(q_copy, query, 1024);

    char* tokens[100];
    int token_count = 0;
    char* tok = strtok(q_copy, " \n\r");
    while (tok) {
        tokens[token_count++] = strdup(tok);
        tok = strtok(NULL, " \n\r");
    }

    char* rpn[100];
    int rpn_count = 0;
    struct Stack op_stack; op_stack.top = -1;

    for (int i = 0; i < token_count; i++) {
        char* t = tokens[i];
        if (strcmp(t, "(") == 0) {
            push(&op_stack, t);
        } else if (strcmp(t, ")") == 0) {
            while (!is_empty(&op_stack) && strcmp(peek(&op_stack), "(") != 0) {
                rpn[rpn_count++] = pop(&op_stack);
            }
            if (!is_empty(&op_stack)) pop(&op_stack);
        } else if (is_op(t)) {
            while (!is_empty(&op_stack) && strcmp(peek(&op_stack), "(") != 0 &&
                   precedence(peek(&op_stack)) >= precedence(t)) {
                rpn[rpn_count++] = pop(&op_stack);
            }
            push(&op_stack, t);
        } else {
            rpn[rpn_count++] = t;
        }
    }
    while (!is_empty(&op_stack)) {
        rpn[rpn_count++] = pop(&op_stack);
    }

    struct IntVector* res_stack[100];
    int res_top = -1;

    for (int i = 0; i < rpn_count; i++) {
        char* t = rpn[i];
        if (is_op(t)) {
            if (strcmp(t, "NOT") == 0) {
                struct IntVector* a = res_stack[res_top--];
                struct IntVector universe;
                init_vector(&universe);
                for(int k=0; k<docStore.size; k++) push_back(&universe, k);
                
                struct IntVector res = difference_sorted(&universe, a);
                
                struct IntVector* res_ptr = (struct IntVector*)malloc(sizeof(struct IntVector));
                *res_ptr = res;
                res_stack[++res_top] = res_ptr;
                
                free_vector(a); free(a);
                free_vector(&universe);
            } else {
                struct IntVector* b = res_stack[res_top--];
                struct IntVector* a = res_stack[res_top--];
                struct IntVector res;
                if (strcmp(t, "AND") == 0) res = intersect_sorted(a, b);
                else res = union_sorted(a, b);
                
                struct IntVector* res_ptr = (struct IntVector*)malloc(sizeof(struct IntVector));
                *res_ptr = res;
                res_stack[++res_top] = res_ptr;
                
                free_vector(a); free(a);
                free_vector(b); free(b);
            }
        } else {
            char stemmed[256];
            char lower_t[256];
            int j = 0;
            for(int k=0; t[k]; k++) lower_t[j++] = to_lower(t[k]);
            lower_t[j] = '\0';
            
            stem(lower_t, stemmed);
            
            struct HashNode* node = get_or_create_term(stemmed);
            struct IntVector* vec = (struct IntVector*)malloc(sizeof(struct IntVector));

            init_vector(vec);
            for(int k=0; k<node->postings.size; k++) push_back(vec, node->postings.data[k]);
            res_stack[++res_top] = vec;
        }
    }

    if (res_top == 0) {
        struct IntVector res = *res_stack[0];
        free(res_stack[0]);
        return res;
    } else {
        struct IntVector empty; init_vector(&empty);
        return empty;
    }
}

int main() {
    init_doc_store(&docStore);

    for(int i=0; i<HASH_TABLE_SIZE; i++) hashTable[i] = NULL;

    clock_t start = clock();
    load_dataset("dataset.txt");
    clock_t end = clock();
    double time_spent = (double)(end - start) / CLOCKS_PER_SEC;
    printf("Время построения индекса: %.4f сек.\n", time_spent);

    char buffer[1024];
    printf("Введите запрос (например, 'moscow AND river'):\n> ");
    while (fgets(buffer, 1024, stdin)) {
        buffer[strcspn(buffer, "\n")] = 0;
        if (strlen(buffer) == 0) break;
        if (strcmp(buffer, "exit") == 0) break;

        struct IntVector res = execute_query(buffer);
        printf("Найдено %d документов:\n", res.size);
        for (int i = 0; i < res.size && i < 10; i++) {
            printf("  [%d] %s\n", res.data[i], get_url(&docStore, res.data[i]));
        }
        if (res.size > 10) printf("  ...и ещё %d\n", res.size - 10);
        
        free_vector(&res);
        printf("> ");
    }

    return 0;
}
