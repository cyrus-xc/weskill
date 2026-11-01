#if defined(__aarch64__)
.text
.p2align 2
.global rh_post_x8
.hidden rh_post_x8
.type rh_post_x8, %function
rh_post_x8:
    /* C args x0 executor x1 location x2 wrapper x3 flag x4 out x5 target. */
    mov x8, x4
    br x5
.size rh_post_x8, .-rh_post_x8

.p2align 2
.global rh_location_x8
.hidden rh_location_x8
.type rh_location_x8, %function
rh_location_x8:
    /* x0 file x1 function w2 line x3 out x4 target. */
    mov x8, x3
    br x4
.size rh_location_x8, .-rh_location_x8
.section .note.GNU-stack,"",%progbits
#elif defined(__x86_64__)
.text
.global rh_post_x8
.hidden rh_post_x8
.type rh_post_x8, @function
rh_post_x8:
    /* SysV C args: executor, location, wrapper, flag, out, target.
     * Non-trivial C++ return is a hidden first argument on x86-64. */
    mov %rcx, %r10
    mov %rdx, %rcx
    mov %rsi, %rdx
    mov %rdi, %rsi
    mov %r8, %rdi
    mov %r10, %r8
    jmp *%r9
.size rh_post_x8, .-rh_post_x8
.global rh_location_x8
.hidden rh_location_x8
.type rh_location_x8, @function
rh_location_x8:
    /* C args: file, function, line, out, target. */
    mov %rcx, %r9
    mov %rdx, %rcx
    mov %rsi, %rdx
    mov %rdi, %rsi
    mov %r9, %rdi
    jmp *%r8
.size rh_location_x8, .-rh_location_x8
.section .note.GNU-stack,"",@progbits
#else
#error This shim requires AArch64 or x86-64
#endif
