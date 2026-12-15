# Rakesh Doc Intel presentation demo

Run the repository's FastAPI app from the repo root with a dedicated synthetic inbox. This launcher uses port **8015** on localhost and loads the repo's existing Python dependencies and root `.env`. It disables LangSmith tracing for this process. The existing workflow endpoint handles the live request. Two demo routes provide a quick OCR preview and a saved response.

## Before presenting

1. Check out `Rakesh-branch` and open the repository root in Terminal. You need `uv`, English Tesseract data and, for the live run, an Anthropic API key in the root `.env` or shell. On macOS, `brew install tesseract` provides the English data. A custom `TESSDATA_PREFIX` should point to the directory containing `eng.traineddata`.
2. Run `./demos/rakesh_doc_intel/Start\ Demo.command` or double-click **Start Demo.command** in Finder. Keep Terminal open. The first start may need internet to download dependencies. Wait for Uvicorn on 127.0.0.1 port 8015.
3. In Postman, use **Import → Files** and choose [Doc Intel OCR.postman_collection.json](Doc%20Intel%20OCR.postman_collection.json). Open **Rakesh Doc Intel • OCR demo**. URLs are included. Keep credentials in the application. Allow at least 180 seconds for a live response if you have a custom request timeout.
4. Send **Check demo server**. Expect HTTP 200 and status `ok`. Send **Read image locally** and choose **Visualize** in the response. Compare the text with [outage.png](doc_intel_inbox/outage.png). The endpoint calls the workflow’s own reader, which uses Pillow to prepare the image and PyMuPDF’s Tesseract OCR with English language data. This step works offline after setup.
5. Expand **November credit**. Send **Live • November hosting credit** once. Each fresh run uses paid Claude API tokens. The launcher checks a US$0.40 budget or a lower configured budget after each model response. The final response may exceed that limit.
6. In **Visualize**, check the four figures below and the image reference. Open **Test Results** for six checks. **Body** shows the actual workflow response, including the answer, cost and timing. Check the workflow status as well as HTTP status. Open `doc_intel_inbox/_digest.md` in this demo folder after a successful run. Each new run replaces that report. Run traces stay under this folder's `tracelogs/`.
7. To stop, press Control+C in the server terminal.

## Three and a half minutes

- **Slide 15, 0:00–0:30.** Show the [incident](doc_intel_inbox/incident.txt), [contract](doc_intel_inbox/contract.pdf) and [invoice](doc_intel_inbox/invoice.docx). Ask whether the provider owes a credit.
- **Slide 16, 0:30–1:25.** Show the extra PNG and the local OCR result, then send the live POST. Explain how Claude extracts the facts, Pydantic checks them and Python does the maths. The scan supports the same incident. The reference NH77120 only appears in the image among the four inputs.
- **Slide 17, 1:25–2:35.** Show the visualisation. 14:02 to 14:49 UTC is 47 minutes of downtime, counted once. November has 43,200 minutes, giving 99.8912% uptime against a 99.9% target. Excluding £600 support from the £5,400 invoice leaves £4,800 eligible. The sample contract gives 10%, or **£480 provisional credit**. A reviewer needs to confirm coverage.
- **Slide 18, 2:35–3:30.** Explain access restrictions and the 25 offline workflow tests. The six Postman assertions check this specific demo.

## Backup

If the model is slow, send **Recorded rehearsal** and choose **Visualize**. This returns the saved [response](recorded/response.json) from an earlier live run with a `recorded` flag. Its trace path identifies the original local run. If the server is unavailable, open [the offline HTML result](recorded/result.html) in a browser or [the saved digest](recorded/digest.md). Identify these as recorded results.

Keep only the four synthetic inputs in this demo inbox. The live run sends extracted text to Claude. A different document or model response can change the results. The application’s normal root inbox is separate.
