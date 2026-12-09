# Test videos

Use `movie.Mjpeg` from the supplied Python teaching example. A copy was placed
here for development. The current `.gitignore` explicitly permits this sample;
`movie-2.Mjpeg` is also permitted; other media files remain ignored. Ensure the sample is present in the CORE VM.

This is the book's length-prefixed format: five ASCII decimal bytes followed by
that many JPEG bytes, repeated for each frame. It is not an arbitrary `.mjpeg`
container. Only the streaming server needs the file.

Start the server with `--video videos/movie.Mjpeg`, and clients with `--watch`.
The default is 20 FPS with continuous looping; frame numbers keep increasing
across loops. Source adaptation is documented in the project README.

The second supplied clip is `movie-2.Mjpeg` (case-sensitive on Linux).
No sample-generation script is needed. Publish both using:

```sh
python3 -m src.main --controller --id Server1 \
  --video video1=videos/movie.Mjpeg --video video2=videos/movie-2.Mjpeg
```

Clients select `--stream video1` or `--stream video2` along with the server IP.
