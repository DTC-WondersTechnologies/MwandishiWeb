#!/usr/bin/env python3
"""
sample.py
---------
Modernized demonstration of the producer/consumer brute-force design used in
https://github.com/bfaure/AES-128_Cracker

Architecture (matches original):
    Producers  -> iterate a keyspace, AES-decrypt the ciphertext,
                  push (key, plaintext) into a shared buffer
    Consumers  -> pull from the buffer, validate plaintext as "English",
                  and set the global FOUND event on success
    Orchestrator -> splits the keyspace across producers, spawns all threads,
                    joins them, reports elapsed time

Modernizations vs. the original repo:
    * Python 3 (no Py2-only code)
    * `cryptography` instead of the deprecated PyCrypto
    * `threading.Event` + `queue.Queue` instead of a raw list
    * Demo block: encrypts a message with a hidden 2-byte suffix,
      then cracks it in under a second

Install:
    pip install cryptography

Run:
    python sample.py
"""

import os
import sys
import time
import threading
import queue

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.backends import default_backend
except ImportError:
    print("Missing dependency: pip install cryptography")
    sys.exit(1)


# ============================================================
# CONFIG (mirrors the tunables in aes_cracker.py)
# ============================================================
NUM_PRODUCERS            = 4
NUM_CONSUMERS            = 2
BUFFER_MAX_SIZE          = 10_000          # was BUFFER_MEMORY_MULTIPLIER
EXEC_THREAD_SLEEP_TIME   = 0.0001          # throttle producers (seconds)
FOUND = threading.Event()                  # global "we cracked it" flag


# ============================================================
# PLAINTEXT HEURISTIC
# ============================================================
ALLOWED_CHARS = set(
    b"abcdefghijklmnopqrstuvwxyz"
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    b"0123456789"
    b" .,!?;:'\"-_()\n\r\t"
)


def check_plaintext(data: bytes) -> bool:
    """Return True iff `data` looks like printable ASCII English.

    Handles PKCS#7 padding on the last block, since a correct key will
    produce well-formed padding while garbage keys usually will not.
    """
    if not data:
        return False

    # Strip PKCS#7 padding if it looks valid.
    pad = data[-1]
    if 1 <= pad <= 16 and data.endswith(bytes([pad]) * pad):
        data = data[:-pad]

    if not data:
        return False

    return all(b in ALLOWED_CHARS for b in data)


# ============================================================
# AES-128-CBC PRIMITIVES
# ============================================================
def _aes_cbc(key: bytes, iv: bytes, data: bytes, encrypt: bool) -> bytes:
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv),
                    backend=default_backend())
    c = cipher.encryptor() if encrypt else cipher.decryptor()
    return c.update(data) + c.finalize()


def encrypt_aes_128_cbc(key: bytes, iv: bytes, plaintext: bytes) -> bytes:
    pad = 16 - (len(plaintext) % 16)
    plaintext = plaintext + bytes([pad]) * pad
    return _aes_cbc(key, iv, plaintext, encrypt=True)


def decrypt_aes_128_cbc(key: bytes, iv: bytes, ciphertext: bytes) -> bytes:
    return _aes_cbc(key, iv, ciphertext, encrypt=False)


# ============================================================
# KEYSPACE  (equivalent to key_t in utils.pyx)
# ============================================================
class KeySpace:
    """A partially-known key.

    `prefix` is the known bytes; `unknown_len` bytes are brute-forced by
    counting from 0 up to (1 << (8 * unknown_len)) - 1.
    """

    def __init__(self, prefix: bytes, unknown_len: int):
        self.prefix = prefix
        self.unknown_len = unknown_len
        self.start = 0
        self.end   = 1 << (8 * unknown_len)

    def make_key(self, n: int) -> bytes:
        return self.prefix + n.to_bytes(self.unknown_len, "big")


# ============================================================
# SHARED BUFFER
# ============================================================
output_buffer: "queue.Queue[tuple[bytes, bytes]]" = queue.Queue(
    maxsize=BUFFER_MAX_SIZE
)


# ============================================================
# PRODUCER
# ============================================================
def producer(ks: KeySpace, ciphertext: bytes, iv: bytes,
             lo: int, hi: int, pid: int) -> None:
    tried = 0
    for n in range(lo, hi):
        if FOUND.is_set():
            break

        key = ks.make_key(n)
        try:
            plain = decrypt_aes_128_cbc(key, iv, ciphertext)
        except Exception:
            continue

        # Backpressure: if the buffer is full, wait briefly, then drop.
        try:
            output_buffer.put((key, plain), timeout=1.0)
        except queue.Full:
            if FOUND.is_set():
                break

        tried += 1
        if EXEC_THREAD_SLEEP_TIME:
            time.sleep(EXEC_THREAD_SLEEP_TIME)

    print(f"[producer {pid}] exhausted range, tried {tried} keys")


# ============================================================
# CONSUMER
# ============================================================
def consumer(cid: int) -> None:
    while not FOUND.is_set():
        try:
            key, plain = output_buffer.get(timeout=1.0)
        except queue.Empty:
            continue

        if check_plaintext(plain):
            print(f"[consumer {cid}] *** FOUND KEY: {key.hex()} ***")
            print(f"[consumer {cid}]     plaintext = {plain!r}")
            FOUND.set()
            return

    print(f"[consumer {cid}] exiting")


# ============================================================
# ORCHESTRATOR
# ============================================================
def crack(ks: KeySpace, ciphertext: bytes, iv: bytes,
          num_producers: int = NUM_PRODUCERS,
          num_consumers: int = NUM_CONSUMERS) -> None:
    FOUND.clear()

    total = ks.end - ks.start
    chunk = max(1, total // num_producers)

    producers = []
    for i in range(num_producers):
        lo = ks.start + i * chunk
        hi = ks.end if i == num_producers - 1 else lo + chunk
        producers.append(
            threading.Thread(target=producer,
                             args=(ks, ciphertext, iv, lo, hi, i),
                             daemon=True)
        )

    consumers = [
        threading.Thread(target=consumer, args=(i,), daemon=True)
        for i in range(num_consumers)
    ]

    t0 = time.perf_counter()
    for t in consumers: t.start()
    for t in producers: t.start()
    for t in producers: t.join()
    for t in consumers: t.join()
    elapsed = time.perf_counter() - t0

    status = "SUCCESS" if FOUND.is_set() else "not found"
    print(f"[main] {status} in {elapsed:.3f}s "
          f"({total/elapsed:,.0f} keys/s)")


# ============================================================
# DEMO
# ============================================================
if __name__ == "__main__":
    # ---- Build a secret key with a known 14-byte prefix + 2 unknown bytes
    prefix       = bytes.fromhex("deadbeefcafebabe0123456789ab")  # 14 bytes
    unknown_part = os.urandom(2)                                   # 2 bytes
    secret_key   = prefix + unknown_part                           # 16 bytes total
    iv           = os.urandom(16)
    message      = b"Hello, AES-128 world!"

    ciphertext = encrypt_aes_128_cbc(secret_key, iv, message)

    print("=" * 60)
    print("AES-128-CBC Brute-Force Demo (producer/consumer design)")
    print("=" * 60)
    print(f"secret key   : {secret_key.hex()}")
    print(f"known prefix : {prefix.hex()}  (first 14 bytes)")
    print(f"unknown      : {unknown_part.hex()}  (last 2 bytes)")
    print(f"keyspace     : 2^16 = {1<<16:,} keys")
    print(f"ciphertext   : {ciphertext.hex()}")
    print(f"iv           : {iv.hex()}")
    print("-" * 60)

    ks = KeySpace(prefix=prefix, unknown_len=2)
    crack(ks, ciphertext, iv)