"""Blocage des sockets Internet pour l'analyse et tous ses processus enfants sous Linux."""

import ctypes as c
import errno
import os
import socket


def offline():
    os.environ.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_DISABLE_IMPLICIT_TOKEN="1",
        DO_NOT_TRACK="1",
        OMP_NUM_THREADS="6",
        TOKENIZERS_PARALLELISM="false",
    )
    for var in ["HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"]:
        os.environ.pop(var, None)
    if os.environ.get("VIDEOFR_THREADS"):
        os.environ["OMP_NUM_THREADS"] = str(int(os.environ["VIDEOFR_THREADS"]))

    # Les sockets Unix (p. ex. bureau) restent disponibles.
    class Compare(c.Structure):
        _fields_ = [("arg", c.c_uint), ("op", c.c_int), ("a", c.c_uint64), ("b", c.c_uint64)]

    sec = c.CDLL("libseccomp.so.2")
    sec.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(sec.seccomp_init(0x7FFF0000))  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("Initialisation du mode hors ligne impossible")
    try:
        syscall = sec.seccomp_syscall_resolve_name(b"socket")
        for domain in (socket.AF_INET, socket.AF_INET6):
            cond = Compare(0, 4, domain, 0)  # SCMP_CMP_EQ
            if sec.seccomp_rule_add_array(ctx, 0x50000 | errno.EPERM, syscall, 1, c.byref(cond)):
                raise RuntimeError("Erreur de règle hors ligne")
        if sec.seccomp_load(ctx):
            raise RuntimeError("Blocage réseau impossible")
    finally:
        sec.seccomp_release(ctx)
