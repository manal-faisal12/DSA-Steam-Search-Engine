"""Downloads the FronkonGames Steam games dataset (CC BY 4.0) from Hugging Face into data/raw.
Run once. Credit: Fronkon Games, the Steam Store API and SteamSpy.
"""
from huggingface_hub import snapshot_download

path = snapshot_download(
    repo_id="FronkonGames/steam-games-dataset",
    repo_type="dataset",
    local_dir="data/raw",
    allow_patterns=["*.parquet", "README.md"],
)
print("Downloaded to:", path)
