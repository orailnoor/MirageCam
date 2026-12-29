"""Downloads the Cactus engine and its three models once, so MirageCam works offline afterwards."""
import os
import sys

os.environ.setdefault("CACTUS_TELEMETRY", "0")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def main():
    import cactus
    from .detector import Detector
    for name, load in (("Mirage (vision, 22 MB)", cactus.Mirage),
                       ("Needle (commands)", lambda: cactus.Cactus(tools=[])),
                       ("Whistle (speech)", lambda: cactus.transcribe([0.0] * 16000)),
                       ("YOLOX (live detection, included)", Detector)):
        print(f"  {name} ...", flush=True)
        load()
    print("  All models are ready.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit(f"  Model setup failed: {error}\n  Check the internet connection and run this again.")
