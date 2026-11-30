#include "Plurals.h"
#include "PluralData.h"

#include <ctype.h>
#include <stddef.h>
#include <string.h>

static uint64_t btrcPluralPow10(uint32_t exp) {
	uint64_t r = 1ULL;
	for (uint32_t i = 0u; i < exp && i < 18u; i++) {
		r *= 10ULL;
	}
	return r;
}

BtrcPluralOperands btrcCorePluralFromInt(long long count) {
	BtrcPluralOperands ops;
	uint64_t mag = count < 0LL ? (uint64_t)(-(count + 1LL)) + 1ULL : (uint64_t)count;
	ops.integerPart = mag;
	ops.fracVisible = 0ULL;
	ops.fracNoZero = 0ULL;
	ops.fracVisibleDigits = 0u;
	ops.fracNoZeroDigits = 0u;
	ops.exponent = 0u;
	ops.hasNonZeroFraction = 0;
	return ops;
}

int btrcCorePluralParseDecimal(const char *literal, BtrcPluralOperands *out) {
	if (literal == NULL || out == NULL) { return 0; }
	const char *p = literal;
	while (*p == ' ' || *p == '\t') { p++; }
	if (*p == '+' || *p == '-') { p++; }
	if (!isdigit((unsigned char)*p)) { return 0; }

	char intDigits[64];
	size_t intLen = 0u;
	while (isdigit((unsigned char)*p)) {
		if (intLen < sizeof(intDigits) - 1u) { intDigits[intLen++] = *p; }
		p++;
	}
	intDigits[intLen] = '\0';

	char fracDigits[64];
	size_t fracLen = 0u;
	if (*p == '.') {
		p++;
		if (!isdigit((unsigned char)*p)) { return 0; }
		while (isdigit((unsigned char)*p)) {
			if (fracLen < sizeof(fracDigits) - 1u) { fracDigits[fracLen++] = *p; }
			p++;
		}
	}
	fracDigits[fracLen] = '\0';

	uint32_t compactExp = 0u;
	if (*p == 'c' || *p == 'C' || *p == 'e' || *p == 'E') {
		p++;
		if (*p == '+') { p++; }
		if (!isdigit((unsigned char)*p)) { return 0; }
		while (isdigit((unsigned char)*p)) {
			uint32_t d = (uint32_t)(*p - '0');
			if (compactExp < 1000000u) { compactExp = compactExp * 10u + d; }
			p++;
		}
	}
	while (*p == ' ' || *p == '\t') { p++; }
	if (*p != '\0') { return 0; }

	/* Apply compact exponent shift to integer and fraction digits per LDML Part 3 §5.1 */
	char fullInt[128];
	size_t fullIntLen = 0u;
	for (size_t i = 0u; i < intLen && fullIntLen < sizeof(fullInt) - 1u; i++) {
		fullInt[fullIntLen++] = intDigits[i];
	}
	size_t fracOffset = 0u;
	uint32_t shift = compactExp;
	while (shift > 0u && fracOffset < fracLen) {
		if (fullIntLen < sizeof(fullInt) - 1u) { fullInt[fullIntLen++] = fracDigits[fracOffset]; }
		fracOffset++;
		shift--;
	}
	while (shift > 0u) {
		if (fullIntLen < sizeof(fullInt) - 1u) { fullInt[fullIntLen++] = '0'; }
		shift--;
	}
	fullInt[fullIntLen] = '\0';

	/* Keep last 18 digits of integer part (all CLDR mods are <= 10^6) */
	uint64_t intVal = 0ULL;
	size_t startIdx = fullIntLen > 18u ? fullIntLen - 18u : 0u;
	for (size_t i = startIdx; i < fullIntLen; i++) {
		intVal = intVal * 10ULL + (uint64_t)(fullInt[i] - '0');
	}
	/* Preserve non-zero status for huge numbers whose low 18 digits are 0 (e.g. 1e18) */
	if (intVal == 0ULL && startIdx > 0u) {
		for (size_t i = 0u; i < startIdx; i++) {
			if (fullInt[i] != '0') { intVal = 1000000000000000ULL; break; }
		}
	}

	size_t remFracLen = fracLen - fracOffset;
	size_t trimmedFracLen = remFracLen;
	while (trimmedFracLen > 0u && fracDigits[fracOffset + trimmedFracLen - 1u] == '0') {
		trimmedFracLen--;
	}

	uint64_t fVal = 0ULL;
	size_t fStart = remFracLen > 18u ? remFracLen - 18u : 0u;
	for (size_t i = fStart; i < remFracLen; i++) {
		fVal = fVal * 10ULL + (uint64_t)(fracDigits[fracOffset + i] - '0');
	}

	uint64_t tVal = 0ULL;
	size_t tStart = trimmedFracLen > 18u ? trimmedFracLen - 18u : 0u;
	for (size_t i = tStart; i < trimmedFracLen; i++) {
		tVal = tVal * 10ULL + (uint64_t)(fracDigits[fracOffset + i] - '0');
	}

	int hasNonZeroFrac = 0;
	for (size_t i = 0u; i < trimmedFracLen; i++) {
		if (fracDigits[fracOffset + i] != '0') { hasNonZeroFrac = 1; break; }
	}

	out->integerPart = intVal;
	out->fracVisible = fVal;
	out->fracNoZero = tVal;
	out->fracVisibleDigits = (uint32_t)remFracLen;
	out->fracNoZeroDigits = (uint32_t)trimmedFracLen;
	out->exponent = compactExp;
	out->hasNonZeroFraction = hasNonZeroFrac;
	return 1;
}

static const BtrcPluralLocaleEntry *btrcPluralLookupExact(const char *tag) {
	int lo = 0;
	int hi = (int)btrcPluralLocaleCount - 1;
	while (lo <= hi) {
		int mid = lo + (hi - lo) / 2;
		int cmp = strcmp(btrcPluralLocales[mid].tag, tag);
		if (cmp == 0) { return &btrcPluralLocales[mid]; }
		if (cmp < 0) { lo = mid + 1; }
		else { hi = mid - 1; }
	}
	return NULL;
}

static const BtrcPluralLocaleEntry *btrcPluralFindLocale(const char *rawTag) {
	if (rawTag == NULL || rawTag[0] == '\0') { return btrcPluralLookupExact("root"); }
	char norm[32];
	size_t len = 0u;
	for (const char *p = rawTag; *p != '\0' && *p != '.' && *p != '@' && len < sizeof(norm) - 1u; p++) {
		char ch = *p == '_' ? '-' : *p;
		norm[len++] = ch;
	}
	norm[len] = '\0';

	/* Lowercase primary subtag, uppercase 2-letter region (e.g. pt-PT) */
	size_t dash = 0u;
	while (dash < len && norm[dash] != '-') {
		norm[dash] = (char)tolower((unsigned char)norm[dash]);
		dash++;
	}
	if (dash < len) {
		size_t segStart = dash + 1u;
		size_t segEnd = segStart;
		while (segEnd < len && norm[segEnd] != '-') { segEnd++; }
		size_t segLen = segEnd - segStart;
		if (segLen == 2u) {
			norm[segStart] = (char)toupper((unsigned char)norm[segStart]);
			norm[segStart + 1u] = (char)toupper((unsigned char)norm[segStart + 1u]);
		} else if (segLen == 4u) {
			norm[segStart] = (char)toupper((unsigned char)norm[segStart]);
			for (size_t i = segStart + 1u; i < segEnd; i++) {
				norm[i] = (char)tolower((unsigned char)norm[i]);
			}
		}
	}

	/* Try exact tag, then trim subtags from the right */
	char probe[32];
	memcpy(probe, norm, len + 1u);
	for (;;) {
		const BtrcPluralLocaleEntry *hit = btrcPluralLookupExact(probe);
		if (hit != NULL) { return hit; }
		char *lastDash = strrchr(probe, '-');
		if (lastDash == NULL) { break; }
		*lastDash = '\0';
	}
	return btrcPluralLookupExact("root");
}

static int btrcPluralEvalRelation(const BtrcPluralRelation *rel, const BtrcPluralOperands *ops) {
	int matched = 0;
	if (rel->operand == 0u) {
		/* Operand 'n': only matches integer ranges when fractional value is zero (hasNonZeroFraction == 0). */
		if (!ops->hasNonZeroFraction) {
			uint64_t val = rel->mod != 0u ? (ops->integerPart % (uint64_t)rel->mod) : ops->integerPart;
			for (uint8_t r = 0u; r < rel->rangeCount; r++) {
				const BtrcPluralRange *rng = &btrcPluralRanges[rel->rangeStart + r];
				if (val >= (uint64_t)rng->lo && val <= (uint64_t)rng->hi) {
					matched = 1;
					break;
				}
			}
		}
	} else {
		uint64_t val = 0ULL;
		switch (rel->operand) {
			case 1u: val = ops->integerPart; break;
			case 2u: val = (uint64_t)ops->fracVisibleDigits; break;
			case 3u: val = (uint64_t)ops->fracNoZeroDigits; break;
			case 4u: val = ops->fracVisible; break;
			case 5u: val = ops->fracNoZero; break;
			case 6u: val = (uint64_t)ops->exponent; break;
			default: val = 0ULL; break;
		}
		if (rel->mod != 0u) {
			val %= (uint64_t)rel->mod;
		}
		for (uint8_t r = 0u; r < rel->rangeCount; r++) {
			const BtrcPluralRange *rng = &btrcPluralRanges[rel->rangeStart + r];
			if (val >= (uint64_t)rng->lo && val <= (uint64_t)rng->hi) {
				matched = 1;
				break;
			}
		}
	}
	(void)btrcPluralPow10;
	return rel->neg ? !matched : matched;
}

int btrcCorePluralEval(const char *localeTag, int kind, const BtrcPluralOperands *ops) {
	if (ops == NULL) { return 5; }
	const BtrcPluralLocaleEntry *entry = btrcPluralFindLocale(localeTag);
	if (entry == NULL) { return 5; }
	uint16_t start = kind == 1 ? entry->ordinalStart : entry->cardinalStart;
	uint8_t count = kind == 1 ? entry->ordinalCount : entry->cardinalCount;
	for (uint8_t i = 0u; i < count; i++) {
		const BtrcPluralCategoryRule *rule = &btrcPluralCategoryRules[start + i];
		for (uint16_t c = 0u; c < rule->clauseCount; c++) {
			const BtrcPluralClause *cl = &btrcPluralClauses[rule->clauseStart + c];
			int allTrue = 1;
			for (uint8_t r = 0u; r < cl->relCount; r++) {
				if (!btrcPluralEvalRelation(&btrcPluralRelations[cl->relStart + r], ops)) {
					allTrue = 0;
					break;
				}
			}
			if (allTrue) { return (int)rule->category; }
		}
	}
	return 5; /* PLURAL_OTHER */
}

int btrcCorePluralEvalInt(const char *localeTag, int kind, long long count) {
	BtrcPluralOperands ops = btrcCorePluralFromInt(count);
	return btrcCorePluralEval(localeTag, kind, &ops);
}

int btrcCorePluralEvalDecimal(const char *localeTag, int kind, const char *literal, int *outCategory) {
	BtrcPluralOperands ops;
	if (!btrcCorePluralParseDecimal(literal, &ops)) { return 0; }
	if (outCategory != NULL) { *outCategory = btrcCorePluralEval(localeTag, kind, &ops); }
	return 1;
}
