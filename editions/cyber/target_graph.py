"""Retired cyber capability: migration errors only, no service or I/O."""
from core.retired_cyber import RetiredService, main


class HostEntity(RetiredService):
    pass

class PortServiceEntity(RetiredService):
    pass

class CredentialEntity(RetiredService):
    pass

class TargetGraph(RetiredService):
    pass

if __name__ == "__main__":
    raise SystemExit(main())
