"""Hardware abstraction layer: sensors and camera, each with a real and a sim backend.

The latch is deliberately NOT here. It lives in edge/access/_latch.py and only the access
controller may import it (design rule 1, enforced by tests/test_latch_isolation.py).
"""
