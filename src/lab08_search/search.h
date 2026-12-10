#ifndef IR_SEARCH_H
#define IR_SEARCH_H
#include "../lab07_index/index.h"
namespace ir {
bool search(IndexReader* index, Slice query, DocIdArray* result, Error* error);
}
#endif
