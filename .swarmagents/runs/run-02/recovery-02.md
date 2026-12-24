# REC-02: second verification round on SBX-01 (2026-12-24)

The verifier reran its reproductions: findings 1-4, 6, 7, 9, 10 fixed; 5 fixed only for a death the
run ends on; 8 still open; two new defects, one introduced by the first repair.

1. (5b) A restart could hide a mid-run death -> restart() checks health before stopping the server and
   fails `app-died` if it was already down; the end-of-run check no longer adds a contradicting pass.
2. (8, new high) The stray hunt matched command lines, which missed a detached `python3 d.py` and
   SIGKILLed an innocent outside `tail -f` that named the box path -> reap() now stops only processes
   whose working directory is inside the sandbox (via /proc or lsof), TERM before KILL, and merely
   reports command-line matches as "left alone" (warn).
3. (new medium) Dropping the /dev/ttys write rule broke pty use inside the sandbox -> the verifier's
   tested rule: (allow pseudo-tty) plus read/write/ioctl on /dev/ttys* only with the
   com.apple.sandbox.pty extension, so other terminals stay closed.
4. (low) The environment probe used ps, which the sandbox always refuses -> it now calls
   sysctl KERN_PROCARGS2 on its unsandboxed parent directly. There is still no runtime probe for
   `open` (it would launch something); the profile test pins the (deny lsopen) rule instead.

Stop condition: test_sandbox.py green on both Pythons, full suite green, verifier confirms 5b, 8 and
the two new findings on its own reproductions.
