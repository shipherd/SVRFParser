#ifndef SVRF_LAYER_FIELDS_H
#define SVRF_LAYER_FIELDS_H

#include "measurement_fields.h"

size_t layer_field_end(const Parser *p,size_t i);
int layer_field_boundary(const Parser *p,size_t i,int allow_prefix);
void layer_field_issue(Parser *p,size_t i,const char *message);
V *layer_field_operand(Parser *p,size_t i,int tag);
V *layer_field_signed(Parser *p,size_t i,const char *message);

#endif
