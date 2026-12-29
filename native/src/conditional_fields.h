#ifndef SVRF_CONDITIONAL_FIELDS_H
#define SVRF_CONDITIONAL_FIELDS_H
#include "internal.h"

typedef V *(*FieldReader)(Parser *p,size_t start,void *context);
typedef int (*FieldOwner)(const Parser *p,size_t start);
size_t choice_peek(Parser *p,Parser *view);
V *field_choice(Parser *p,const Parser *view,size_t start,FieldReader read,void *context,FieldOwner owns_error);
#endif
