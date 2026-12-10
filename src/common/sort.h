#ifndef IR_SORT_H
#define IR_SORT_H
#include "core.h"
#include <stdlib.h>
#include <string.h>
namespace ir {
template <class T, class Compare>
bool merge_sort(T* values, size_t count, Compare compare, Error* error) {
    if (count < 2) {
        return true;
    }
    if (count > SIZE_MAX / sizeof(T)) {
        return fail(error, 3, "Переполнение сортировки");
    }
    T* temporary = static_cast<T*>(malloc(count * sizeof(T)));
    if (!temporary) {
        return fail(error, 3, "Недостаточно памяти сортировки");
    }
    for (size_t width = 1; width < count;) {
        for (size_t begin = 0;
             begin<count; begin += width>(count - begin) / 2 ? count - begin : width * 2) {
            size_t middle = begin + (width < count - begin ? width : count - begin);
            size_t finish = middle + (width < count - middle ? width : count - middle);
            size_t a = begin, b = middle, out = begin;
            while (a < middle && b < finish) {
                temporary[out++] = compare(values[a], values[b]) <= 0 ? values[a++] : values[b++];
            }
            while (a < middle) {
                temporary[out++] = values[a++];
            }
            while (b < finish) {
                temporary[out++] = values[b++];
            }
        }
        memcpy(values, temporary, count * sizeof(T));
        if (width > count / 2) {
            break;
        }
        width *= 2;
    }
    free(temporary);
    return true;
}
} // namespace ir
#endif
