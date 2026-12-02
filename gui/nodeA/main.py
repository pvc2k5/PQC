"""Launch the Node A ML-KEM-768 Tkinter client."""
import tkinter as tk

from gui import create_app


def main() -> None:
    root = tk.Tk()
    create_app(root)
    root.mainloop()


if __name__ == "__main__":
    main()
