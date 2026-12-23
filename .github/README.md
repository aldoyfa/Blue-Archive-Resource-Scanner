# Blue Archive Resource Scanner (Linux fork)

A fork of [FleetingComet/Blue-Archive-Resource-Scanner](https://github.com/FleetingComet/Blue-Archive-Resource-Scanner) that can also scan the **Steam version of Blue Archive on Linux**.

The scanner itself is FleetingComet's work. For features, usage, exporters and the disclaimer, read the [original README](../README.md) and the [documentation](https://fleetingcomet.github.io/BA-Resource-Scanner-Docs/).

## What's different here

- **Linux desktop mode** for the Steam (Proton) client, on Hyprland only.
- **More items in the report**, such as Elephs, gifts and choice boxes.
- **More accurate counts**: an item you don't own no longer borrows the count of one with a similar name.

## Setup on Linux

You need Python 3.13+, [uv](https://github.com/astral-sh/uv), Hyprland, `grim`, and `ydotool` with its `ydotoold` service running.

```bash
git clone https://github.com/aldoyfa/Blue-Archive-Resource-Scanner.git
cd Blue-Archive-Resource-Scanner
uv sync
uv run python -m app
```

1. Open Blue Archive and leave it on the home screen.
2. In Settings, choose the PC client platform and what to scan.
3. Press **Run Scanner**, and leave the mouse alone until it finishes.

Results are saved in `output/`.

## Issues

Report problems with Linux mode or the changes above [to me](https://github.com/aldoyfa/Blue-Archive-Resource-Scanner/issues). For anything else, use the [original repo](https://github.com/FleetingComet/Blue-Archive-Resource-Scanner/issues).

## License

[MIT](../LICENSE), same as the original. This is an unofficial fan project, not affiliated with Nexon.
