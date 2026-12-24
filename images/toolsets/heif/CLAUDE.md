- HEIC photos: the system `python3` has pillow-heif, and Pillow opens them after
  `pillow_heif.register_heif_opener()`. A project environment can't see it.
