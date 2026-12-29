/* Generated from specification data; see tests/check_tables.py. */
static const ScalarClause scalar_clauses[]={
    {"D", 0, NULL},
    {"WELL_STEP", 0, NULL},
    {"RX1", 0, NULL},
    {"RY1", 0, NULL},
    {"RX2", 2, NULL},
    {"RY2", 0, NULL},
    {"DRCGRID", 1, "DRCGRID"},
};
static const ScalarGrammar scalar_grammars[]={
    {"DRC EXECUTE LUP_GROW", 2, 7, scalar_clauses+0},
};
