# Examples

- `rs422_channel.py`: one RS422 channel (M1 prototype). `python examples/rs422_channel.py 100 1e6 lossy`
- `sketch_rs422_channel.py`: the phase 0 design sketch the pin API was signed off on (kept as
  evidence for the decision; `rs422_channel.py` is the runnable version).
- `rf_front_end_envelope.py`: synthetic RF front end (band switches, filters, LNA powered by a
  load switch) on the shared timeline: RF gain over time and S21 snapshots (M6 stage B1).
  `python examples/rf_front_end_envelope.py plot.png`
