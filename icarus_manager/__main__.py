import sys

from icarus_manager.settings import Settings


def main() -> int:
    try:
        settings = Settings.load()
        problem = None
    except (OSError, ValueError) as e:
        settings, problem = Settings(), e
    from icarus_manager.ui.app import App
    app = App(settings)
    if problem:
        app.after(400, lambda: app.problem(ValueError(
            f"{settings.path} could not be read, so default settings are in use. Saving will replace it. ({problem})")))
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
