# Immagine in cui `manga lora train` esegue kohya-ss sd-scripts. La costruisce scripts/setup_sd_scripts.sh.
# Tutto ciò che si scarica è bloccato: digest, commit o sha256. Il digest vale più del tag, che può cambiare.
FROM python:3.15-slim-bookworm@sha256:d774b04182cb28e408cc2857045ca7de23fcd4e813e901ea7c7038c0f43c8017

# Versioni e hash di tutte le librerie, anche indirette; --no-deps: niente che non sia nell'elenco.
COPY requirements.lock /tmp/requirements.lock
RUN pip install --no-cache-dir --no-deps --require-hashes --only-binary :all: -r /tmp/requirements.lock

# v0.13.1: il commit non cambia, un tag potrebbe.
ADD https://github.com/kohya-ss/sd-scripts.git#88ff6b5391e89822d0463df8769591273d0d28b1 /opt/sd-scripts

# I due tokenizer di SDXL, che sd-scripts scaricherebbe al primo avvio: il container non ha la rete.
# La cartella di ciascuno ha il nome che sd-scripts cerca in tokenizer_cache_dir.
RUN HF_HOME=/tmp/hf python -c "\
from transformers import CLIPTokenizer; \
[CLIPTokenizer.from_pretrained(name, revision=commit).save_pretrained('/opt/tokenizers/' + name.replace('/', '_')) \
for name, commit in { \
'openai/clip-vit-large-patch14': '32bd64288804d66eefd0ccbe215aa642df71cc41', \
'laion/CLIP-ViT-bigG-14-laion2B-39B-b160k': '743c27bd53dfe508a0ade0f50698f99b39d03bec'}.items()]" \
    && rm -rf /tmp/hf

# HOME: l'unica cartella scrivibile, oltre a quella dei risultati, è /tmp.
ENV HF_HUB_OFFLINE=1 HOME=/tmp PYTHONUNBUFFERED=1
WORKDIR /opt/sd-scripts
# Mai root; manga lora train usa l'utente che lancia il comando, così i risultati sono suoi.
USER 1000:1000
