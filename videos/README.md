# Test videos

The supplied teaching clips are `movie.Mjpeg` and `movie-2.Mjpeg` (case-sensitive
on Linux). Both are permitted by `.gitignore`; other local media remain ignored.
Ensure both files are copied/committed when transferring the project to CORE.

Use the book format: five ASCII decimal length bytes followed by a JPEG, repeated.
Only servers need these files. Publish both with:

```sh
python3 -m src.main --controller --id Server1 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg
```

Clients select the source IP and `--stream video1` or `--stream video2`.
Each source is paced at 20 FPS by default and loops with increasing frame IDs.
There is no sample-generation script; the second clip is supplied by the user.
