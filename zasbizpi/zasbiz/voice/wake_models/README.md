# Custom "Zasbiz" wake word — training recipe

The pre-trained openWakeWord models (`hey_jarvis`, `alexa`, etc.) didn't fire reliably for Sir's voice on the Bluetooth headset. Picovoice Porcupine is the production option but requires a free signup. **This folder is the truly-no-third-party-signup path:** train a custom openWakeWord model for "Zasbiz" on Google Colab's free GPU.

Total cost: **$0**. Sir's time: **~10 minutes hands-on, 1-2 hours of unattended Colab GPU compute**.

## What you need

- A Google account (you already have one — same one Sir's logged in to Chrome with)
- That's it.

## The recipe

### 1. Open the notebook in Colab

Upload [`Train_Zasbiz_Wake.ipynb`](Train_Zasbiz_Wake.ipynb) to your Google Drive, then right-click → Open with → Google Colaboratory.

(Or, drag-and-drop the file into <https://colab.research.google.com/>.)

### 2. Set the GPU runtime

Top menu: **Runtime** → **Change runtime type** → **Hardware accelerator: T4 GPU** → Save.

(Colab gives free T4s with daily-rotating availability. If they refuse you, try again in a few hours, or settle for CPU and let it run overnight.)

### 3. Run all cells

**Runtime** → **Run all**. The notebook walks itself through:

- pip-installing `openwakeword[full]` + `piper-tts`
- Generating ~2,000 synthetic "Zasbiz" audio samples (different voices, pitches, speeds)
- Downloading negative-sample / background-noise datasets
- Training a small CNN for ~1–2 hours on the T4
- Validating that the model fires on a held-out "Zasbiz" sample and stays silent on background speech
- Packaging `zasbiz.onnx` (and `zasbiz.tflite` as a backup)
- Triggering a browser download of the model files

You don't need to type anything; just wait. Watch the loss curve in cell ~7 to see training progress.

### 4. Drop the model into Zasbiz

Once `zasbiz.onnx` downloads to your Windows machine (typically ends up in `C:\Users\prant\Downloads\zasbiz.onnx`), move it into this folder:

```powershell
Move-Item "$env:USERPROFILE\Downloads\zasbiz.onnx" "C:\Users\prant\Desktop\zasbiz\zasbiz\voice\wake_models\zasbiz.onnx"
```

### 5. Tell Zasbiz to use it

Open `C:\Users\prant\Desktop\zasbiz\.env` in Notepad and add:

```
ZASBIZ_CUSTOM_WAKE_MODEL=zasbiz/voice/wake_models/zasbiz.onnx
ZASBIZ_WAKE_THRESHOLD=0.5
```

(If "Zasbiz" misfires too often, raise the threshold to 0.6 or 0.7. If it never fires, drop it to 0.3-0.4. The notebook prints a recommended threshold based on its own validation, around step 9.)

### 6. Run the voice daemon in wake-word mode

```powershell
cd C:\Users\prant\Desktop\zasbiz
.\.venv\Scripts\Activate.ps1
python -m zasbiz.voice --use-wake-word
```

Say **"Zasbiz"** — you should hear the confirmation beep, after which Zasbiz captures your query and the conversation flows like in the UI.

## Tips

**Bluetooth audio limitation:** even a custom-trained model will lose accuracy on Bluetooth headset mics because the HFP profile compresses audio aggressively. A USB mic is dramatically better. If you keep using the BT mic, lower the threshold (0.3-0.4) and accept some false positives.

**Re-training with your real voice:** the synthetic samples cover the general phonetics. If you want personalized accuracy, the notebook has an optional cell to upload 20-30 of your own recordings of "Zasbiz". That fine-tuning step adds another ~30 minutes but boosts hit rate noticeably.

**Updating the model later:** just re-run the notebook. Training is reproducible (seeded). Drop the new `.onnx` in over the old one.

## Files in this folder

| File | What it is |
|---|---|
| `README.md` | This file |
| `Train_Zasbiz_Wake.ipynb` | The Colab training notebook |
| `zasbiz.onnx` | (after training) The custom wake-word model — gitignored |
| `zasbiz.tflite` | (after training) tflite backup — gitignored |

The trained `.onnx` is gitignored because it's a large binary build artifact; re-train if you switch machines or want to re-tune.
