import json
import os
import unittest

from spotdiff.chrome import Pipe


class PipeTest(unittest.TestCase):
    def test_framing_and_timeout(self):
        r1, w1 = os.pipe()
        r2, w2 = os.pipe()
        ours = Pipe(w1, r2)          # we write on w1, read on r2
        peer_w = os.fdopen(w2, "wb", buffering=0)
        peer_w.write(json.dumps({"id": 1}).encode() + b"\0" + json.dumps({"id": 2, "x": "a\\u0000b"}).encode())
        self.assertEqual(ours.recv(timeout=1), {"id": 1})
        with self.assertRaises(TimeoutError):
            ours.recv(timeout=0.05)  # second message is incomplete (no NUL yet)
        peer_w.write(b"\0")
        self.assertEqual(ours.recv(timeout=1)["x"], "a\x00b")
        ours.send({"id": 3})
        self.assertEqual(os.read(r1, 100), b'{"id": 3}\0')
        peer_w.close()
        self.assertIsNone(ours.recv(timeout=1))
        ours.close()
        os.close(r1)


if __name__ == "__main__":
    unittest.main()
