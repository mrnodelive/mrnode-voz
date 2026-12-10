"""MRnode voz - punto de entrada."""

import sys
import traceback


def main():
    try:
        import gui
        gui.run()
    except Exception:
        detail = traceback.format_exc()
        try:
            import tkinter
            from tkinter import messagebox
            root = tkinter.Tk()
            root.withdraw()
            messagebox.showerror("MRnode voz - error", detail)
        except Exception:
            print(detail)
        sys.exit(1)


if __name__ == "__main__":
    main()
