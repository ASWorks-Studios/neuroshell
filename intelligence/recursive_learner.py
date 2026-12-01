"""Retired cyber capability: migration errors only, no service or I/O."""
from core.retired_cyber import RetiredService, main


class FailureCategory(RetiredService):
    pass

class CorrectionDelta(RetiredService):
    pass

class RecursiveLearner(RetiredService):
    pass

if __name__ == "__main__":
    raise SystemExit(main())
