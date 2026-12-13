/* SPDX-FileCopyrightText: 2026 Dan Finster and the Desert Sage Contributors */
/* SPDX-License-Identifier: BSD-4-Clause OR AGPL-3.0-or-later */
/*
 * runtime/tests/fuzz/replay_main.c built with DS_REPLAY_LAWFUL: the replay
 * sets the step check's process-wide default (rete/lawful.h) before
 * LLVMFuzzerInitialize, so every engine it makes runs the check, and each
 * record the check hands over reaches stderr under a line naming the input
 * being replayed, or `(no input)` outside one.
 *
 * The replay runs in this process, under a target of this file's that makes
 * and frees one engine at its initialization and one per input. Its one input
 * is this binary, which the run step reads; stderr is read back through a
 * pipe.
 */
#define DS_REPLAY_LAWFUL 1
#define main replay_main
#include "../../fuzz/replay_main.c"
#undef main

#include <unistd.h>

#include "libds.h"

static int g_fails;
#define CHECK(cond, msg)                                                     \
    do { if (!(cond)) {                                                      \
        fprintf(stderr, "FAIL [%s]: %s (%s:%d)\n",                           \
                __func__, (msg), __FILE__, __LINE__);                        \
        g_fails++;                                                           \
    } } while (0)

static int g_inputs;

static void make_and_free_an_engine(void)
{
    ds_engine_config_t cfg = {0};
    ds_engine_t *e = NULL;
    if (ds_engine_new(&cfg, &e).status == DS_OK && e != NULL)
        ds_engine_free(e);
}

int LLVMFuzzerInitialize(int *argc, char ***argv)
{
    (void) argc;
    (void) argv;
    make_and_free_an_engine();
    return 0;
}

int LLVMFuzzerTestOneInput(const uint8_t *data, size_t size)
{
    (void) data;
    (void) size;
    g_inputs++;
    make_and_free_an_engine();
    return 0;
}

/* The replay of `input`, with what it wrote to stderr in `out`. */
static int replay_captured(const char *input, char *out, size_t cap)
{
    int fds[2];
    out[0] = '\0';
    if (pipe(fds) != 0) return -1;
    fflush(stderr);
    const int saved = dup(STDERR_FILENO);
    if (saved < 0 || dup2(fds[1], STDERR_FILENO) < 0) return -1;
    close(fds[1]);

    char name[] = "replay";
    char path[512];
    snprintf(path, sizeof path, "%s", input);
    char *argv[] = { name, path, NULL };
    const int rc = replay_main(2, argv);

    fflush(stderr);
    dup2(saved, STDERR_FILENO);
    close(saved);
    size_t got = 0;
    for (ssize_t n; got + 1 < cap
            && (n = read(fds[0], out + got, cap - 1 - got)) > 0;)
        got += (size_t) n;
    close(fds[0]);
    out[got] = '\0';
    return rc;
}

static void test_each_record_names_the_input(const char *self)
{
    static char out[16384];
    const int rc = replay_captured(self, out, sizeof out);
    printf("%s", out);
    CHECK(rc == 0, "the replay exits 0");
    CHECK(g_inputs == 1, "the target ran the one input");
    CHECK(strstr(out, "replay: ran 1 input(s)\n") != NULL,
          "and the replay says so");

    char want[600];
    snprintf(want, sizeof want, "replay-lawful: census %s\nlawful: no program\n",
             self);
    CHECK(strstr(out, want) != NULL,
          "the engine made for the input hands over its census, under a line "
          "naming the input");
    CHECK(strstr(out, "replay-lawful: census (no input)\nlawful: no program\n")
              != NULL,
          "the engine LLVMFuzzerInitialize made hands over its census, under "
          "(no input)");
    CHECK(strstr(out, "replay-lawful: failure") == NULL,
          "and no step was refused");
}

int main(int argc, char **argv)
{
    (void) argc;
    printf("=== test_replay_lawful ===\n");
    test_each_record_names_the_input(argv[0]);
    if (g_fails) {
        fprintf(stderr, "test_replay_lawful: %d FAILURE(S)\n", g_fails);
        return 1;
    }
    printf("=== test_replay_lawful: ALL PASSED ===\n");
    return 0;
}
