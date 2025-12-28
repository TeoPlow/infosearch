#include <cstring>

const char* SUFFIXES[] = {
    "иями", "ями", "ами", "ией", "иям", "ием", "иях", "ев", "ов", "ие", "ые", "ее", "ие",
    "ыми", "ими", "ей", "ой", "ий", "ый", "ой", "ем", "им", "ом", "ам", "ах", "ях", "ую", "юю",
    "ая", "яя", "ою", "ею", "их", "ых", "ию", "ью", "я", "а", "е", "и", "й", "о", "у", "ы", "ь", "ю",
    NULL
};

void stem(const char* input_word, char* output_buffer) {
    strcpy(output_buffer, input_word);
    
    int len = strlen(input_word);

    if (len <= 3) return;

    for (int k = 0; SUFFIXES[k] != NULL; k++) {
        const char* sfx = SUFFIXES[k];
        int sfx_len = strlen(sfx);

        if (len > sfx_len + 1) {

            const char* word_end = input_word + len - sfx_len;
            
            if (strcmp(word_end, sfx) == 0) {

                strncpy(output_buffer, input_word, len - sfx_len);
                output_buffer[len - sfx_len] = '\0';
                return;
            }
        }
    }
}
