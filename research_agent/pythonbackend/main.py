import sys

try:
    from pythonbackend.agent.orchestrator import main
except ModuleNotFoundError:
    from agent.orchestrator import main


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
