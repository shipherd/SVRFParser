#ifndef SVRF_DIRECTIVE_SCALARS_H
#define SVRF_DIRECTIVE_SCALARS_H

#include "measurement_fields.h"

int scalar_boundary(const Parser *p,size_t i,int in_field);
size_t scalar_peek(Parser *p);
void scalar_issue(Parser *p,size_t i,Str message);
int scalar_reserved(const Parser *p,size_t i);
V *directive_scalar(Parser *p,size_t i,const char *command,const char *label,
                    int (*reserved)(const Parser *,size_t));

#endif
