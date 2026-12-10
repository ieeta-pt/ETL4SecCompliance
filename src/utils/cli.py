COMPONENTS = ["all", "extract", "transform", "validate", "load", "index"]
USAGE = "[ERROR] Supported args: [--{all|extract|transform|validate|load|index}] [--runs N] [--no-times]"


def parse_args(args: list[str]) -> tuple[str, int, bool] | None:
    """Returns (pipeline_components, runs, save_times), or None if the args are invalid."""
    pipeline_components = "all"
    runs = 1
    save_times = True

    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("--runs"):
            value = arg.split("=", 1)[1] if "=" in arg else (args[i + 1] if i + 1 < len(args) else None)
            if "=" not in arg:
                i += 1
            if value is None or not value.isdigit() or int(value) < 1:
                print("[ERROR] --runs expects a positive integer")
                print(USAGE)
                return None
            runs = int(value)
        elif arg == "--no-times":
            save_times = False
        elif arg[:2] == "--" and arg[2:] in COMPONENTS:
            pipeline_components = arg[2:]
        else:
            print("[ERROR] Unknown argument '" + arg + "'")
            print(USAGE)
            return None
        i += 1

    return pipeline_components, runs, save_times
