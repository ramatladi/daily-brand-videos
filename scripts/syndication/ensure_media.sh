#!/usr/bin/env bash
# Run only on the disposable Ubuntu runner. Keep the package sources scoped
# to these commands so an unrelated vendor feed cannot break a video render.
set -euo pipefail

packages=()
if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null; then
    packages+=(ffmpeg)
fi
font=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf
if [[ ${1:-} == --fonts && ! -f $font ]]; then
    packages+=(fonts-dejavu-core)
fi

if (( ${#packages[@]} )); then
    source_list=/etc/apt/sources.list.d/ubuntu.sources
    if [[ ! -s $source_list ]]; then
        source_list=/etc/apt/sources.list
    fi
    [[ -s $source_list ]] || { echo "::error::Ubuntu package sources are missing"; exit 1; }
    opts=(-o "Dir::Etc::SourceList=$source_list" -o Dir::Etc::SourceParts=- -o Acquire::Retries=3)
    sudo apt-get "${opts[@]}" update -qq
    sudo apt-get "${opts[@]}" install -y -qq "${packages[@]}"
fi
ffmpeg -version >/dev/null
ffprobe -version >/dev/null
if [[ ${1:-} == --fonts ]]; then
    test -f "$font"
fi
