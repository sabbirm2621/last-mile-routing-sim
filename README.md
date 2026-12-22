# Last-Mile Routing Simulation: Fixed Zones vs. Optimized Routes

Same city, same 560 delivery stops, same 4 trucks. Two ways to plan the day.

- **Plan A, zone dispatch:** the map is split into 4 fixed zones, one truck per zone, and each driver goes to the nearest stop next.
- **Plan B, OR-Tools VRP:** Google OR-Tools plans every route on actual street distances and balances the work across trucks.

## Results

| | Plan A | Plan B |
|---|---|---|
| Miles | 86.1 | 73.5 (-14.7%) |
| Last truck back | 16:54 | 14:42 (2h 12m sooner) |
| Cost per day | $797 | $757 |
| Saved per year | | ~$12K on 4 trucks, ~$300K at 100 |

Assumptions: simulated city grid, 12 mph average, 2 min per stop, $0.85/mile, $28/hr driver, 300 working days.

## Files

- `sim.py` builds the street network, places the stops, solves both plans and saves `routes.json`
- `render2.py` turns `routes.json` into the animation (`route_sim.mp4`)

## Run it

```
pip install ortools networkx cairocffi numpy
python sim.py
python render2.py
```

Rendering needs FFmpeg and the Cairo system library, which `pip install cairocffi` does not include:

```
brew install cairo ffmpeg             # macOS
sudo apt install libcairo2 ffmpeg     # Debian/Ubuntu
```

To use real streets from OpenStreetMap instead of the simulated grid, run `pip install osmnx` and set `USE_REAL_STREETS = True` in `sim.py`. Each stop needs its own intersection, so on a small map the number of stops is reduced to fit.

## Stack

Python, NetworkX, Google OR-Tools, Cairo, FFmpeg
