from habitus.config import load
from habitus.db import migrate
from habitus.snapshot import recompute

if __name__ == "__main__":
    config = load()
    migrate(config)
    print(recompute(config)["updated_at"])
