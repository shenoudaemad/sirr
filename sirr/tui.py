"""A small terminal UI for searching the local index (curses)."""
import curses
import textwrap

from . import search as search_mod


def interactive(store, initial=""):
    def loop(screen):
        curses.curs_set(1)
        screen.keypad(True)
        query = initial
        results = []
        notes = []
        selected = 0
        message = "type a query, Enter to search, q to quit"
        while True:
            screen.erase()
            height, width = screen.getmaxyx()
            try:
                screen.addstr(0, 0, " sirr " + "-" * max(0, width - 8), curses.A_REVERSE)
                screen.addstr(1, 1, "search: " + query)
                if notes:
                    screen.addstr(2, 1, ("interpreted: " + "; ".join(notes))[: width - 2],
                                  curses.A_DIM)
                line = 3
                screen.addstr(line, 0, "-" * width, curses.A_DIM)
                line += 1
                for index, row in enumerate(results):
                    attr = curses.A_REVERSE if index == selected else curses.A_NORMAL
                    head = "%s  %s" % (row["url"], row["title"])[: width - 2]
                    screen.addstr(line, 1, head, attr)
                    line += 1
                    for chunk in textwrap.wrap(row["snippet"], width - 6)[:2]:
                        screen.addstr(line, 4, chunk[: width - 5], curses.A_DIM)
                        line += 1
                    if line > height - 3:
                        break
                screen.addstr(height - 1, 0, (" " + message)[: width - 1], curses.A_REVERSE)
            except curses.error:
                pass
            screen.refresh()
            key = screen.getch()
            if key in (ord("q"), 27):
                return
            if key in (curses.KEY_DOWN, ord("j")):
                selected = min(selected + 1, max(0, len(results) - 1))
            elif key in (curses.KEY_UP, ord("k")):
                selected = max(0, selected - 1)
            elif key in (curses.KEY_BACKSPACE, 127, 8):
                query = query[:-1]
            elif key in (10, 13, curses.KEY_ENTER):
                results, notes = search_mod.run(store, query, limit=50)
                selected = 0
                message = "%d result(s)" % len(results)
            elif 32 <= key < 127:
                query += chr(key)

    curses.wrapper(loop)


def plain(store, query, limit=10):
    results, notes = search_mod.run(store, query, limit=limit)
    if notes:
        print("interpreted: " + "; ".join(notes))
    for row in results:
        print("%s\n  %s\n  visited %s\n" % (row["title"], row["url"], row["fetched_at"]))
    if not results:
        print("no results")
    return results
