"""Mantem a memoria baixa: limita as threads das bibliotecas numericas e, no Linux,
faz o alocador devolver os blocos grandes ao sistema."""
import ctypes, os, sys


def tune():
    # OpenBLAS/OpenMP reservam ~100 MB de area privada por thread de trabalho. As grades
    # daqui sao pequenas (256x249), entao uma thread basta: economiza centenas de MB.
    for k in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
        os.environ.setdefault(k, "1")
    if not sys.platform.startswith("linux"):
        return
    try:
        c = ctypes.CDLL("libc.so.6")
        c.mallopt(-3, 1 << 20)      # M_MMAP_THRESHOLD: blocos > 1 MB vao e voltam direto
        c.mallopt(-8, 2)            # M_ARENA_MAX
        c.mallopt(-1, 1 << 20)      # M_TRIM_THRESHOLD
    except (OSError, AttributeError):
        pass
