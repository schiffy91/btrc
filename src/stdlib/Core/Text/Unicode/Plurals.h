#ifndef BTRC_CORE_TEXT_UNICODE_PLURALS_H
#define BTRC_CORE_TEXT_UNICODE_PLURALS_H

#include <stdint.h>

typedef struct BtrcPluralOperands {
	uint64_t integerPart;
	uint64_t fracVisible;
	uint64_t fracNoZero;
	uint32_t fracVisibleDigits;
	uint32_t fracNoZeroDigits;
	uint32_t exponent;
	int hasNonZeroFraction;
} BtrcPluralOperands;

int btrcCorePluralParseDecimal(const char *literal, BtrcPluralOperands *out);
BtrcPluralOperands btrcCorePluralFromInt(long long count);
int btrcCorePluralEval(const char *localeTag, int kind, const BtrcPluralOperands *ops);
int btrcCorePluralEvalInt(const char *localeTag, int kind, long long count);
int btrcCorePluralEvalDecimal(const char *localeTag, int kind, const char *literal, int *outCategory);

#endif
