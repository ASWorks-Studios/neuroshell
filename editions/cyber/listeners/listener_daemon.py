"""Retired cyber capability: migration errors only, no service or I/O."""
from core.retired_cyber import RetiredService, main


class ListenerConfig(RetiredService):
    pass

class ListenerManager(RetiredService):
    pass

if __name__ == "__main__":
    raise SystemExit(main())
