/* Copyright (C) 2026 LetramChi and contributors. AGPL-3.0, with the terms of NOTICE.md */
/* The few functions of the console's libraries that wasm/test.py needs. The port has all of them: this is not it. */
char *game_strncpy(char *dst, const char *src, int n)
{
    int i = 0;

    for (; i < n && src[i]; i++) dst[i] = src[i];
    for (; i < n; i++) dst[i] = 0;
    return dst;
}
/* the game calls these with its own names (-Dmemset=game_memset) */
void *game_memset(void *dst, int c, unsigned n) { unsigned char *d = dst; while (n--) *d++ = c; return dst; }
void *game_memcpy(void *dst, const void *src, unsigned n) { unsigned char *d = dst; const unsigned char *s = src; while (n--) *d++ = *s++; return dst; }
