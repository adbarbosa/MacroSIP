/* SPDX-License-Identifier: GPL-3.0-only */
/* Terminal services for the CLI only. No signal handler calls into Rust or PJ. */
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdlib.h>

#ifdef _WIN32
#include <windows.h>
static volatile LONG interrupted;
static HANDLE input;
static DWORD original;
static BOOL is_console;

static BOOL WINAPI on_control(DWORD kind) {
    if (kind == CTRL_C_EVENT || kind == CTRL_BREAK_EVENT) {
        InterlockedExchange(&interrupted, 1);
        return TRUE;
    }
    return FALSE;
}

int ms_terminal_echo(int enabled) {
    DWORD mode;
    if (!is_console || !GetConsoleMode(input, &mode)) return -1;
    mode = enabled ? ((mode & ~ENABLE_ECHO_INPUT) | (original & ENABLE_ECHO_INPUT))
                   : (mode & ~ENABLE_ECHO_INPUT);
    return SetConsoleMode(input, mode) ? 0 : -1;
}

static void restore_terminal(void) {
    if (is_console) (void)ms_terminal_echo(1);
}

int ms_terminal_init(void) {
    input = GetStdHandle(STD_INPUT_HANDLE);
    is_console = GetConsoleMode(input, &original);
    return atexit(restore_terminal) == 0 && SetConsoleCtrlHandler(on_control, TRUE) ? 0 : -1;
}

int ms_terminal_stopped(void) {
    return InterlockedCompareExchange(&interrupted, 0, 0) != 0;
}
#else
#include <signal.h>
#include <termios.h>
#include <unistd.h>
static volatile sig_atomic_t interrupted;
static struct termios original;
static int is_console;

static void on_signal(int signo) {
    (void)signo;
    interrupted = 1;
}

int ms_terminal_echo(int enabled) {
    struct termios mode;
    if (!is_console || tcgetattr(STDIN_FILENO, &mode) != 0) return -1;
    mode.c_lflag = (mode.c_lflag & ~(ECHO | ECHONL))
                 | (enabled ? original.c_lflag & (ECHO | ECHONL) : 0);
    return tcsetattr(STDIN_FILENO, TCSANOW, &mode);
}

static void restore_terminal(void) {
    if (is_console) (void)ms_terminal_echo(1);
}

int ms_terminal_init(void) {
    struct sigaction action = {0};
    action.sa_handler = on_signal;
    sigemptyset(&action.sa_mask);
    is_console = tcgetattr(STDIN_FILENO, &original) == 0;
    return atexit(restore_terminal) == 0 &&
           sigaction(SIGINT, &action, NULL) == 0 &&
           sigaction(SIGTERM, &action, NULL) == 0 ? 0 : -1;
}

int ms_terminal_stopped(void) { return interrupted != 0; }
#endif
