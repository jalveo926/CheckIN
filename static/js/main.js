import { submitImage } from "./api.js";
import { captureFrame, openCamera, stopCamera } from "./camera.js";
import { renderHistory } from "./history.js";

const byId = id => document.getElementById(id);
const workspace = byId("workspace");
const history = byId("history");
const digital = byId("digital");
const physical = byId("physical");
const files = byId("files");
const preview = byId("preview");
const video = byId("camera");
const capture = byId("capture");
const verify = byId("verify");
const previous = byId("previous");
const next = byId("next");
const status = byId("status");
const viewResult = byId("view-result");

let selectedFiles = [];
let fileIndex = 0;
let image = null;
let previewURL;
let stream;
let cameraRequest = 0;
let historyRequest;
let resultId;
let mode = "digital";
let unsavedCapture = false;
let busy = false;

function showImage(nextImage) {
    if (previewURL) URL.revokeObjectURL(previewURL);
    image = nextImage;
    resultId = null;
    previewURL = image ? URL.createObjectURL(image) : null;
    if (previewURL) preview.src = previewURL;
    else preview.removeAttribute("src");
    preview.hidden = !image;
    video.hidden = Boolean(image) || !stream;
    byId("empty-preview").hidden = !preview.hidden || !video.hidden;
    verify.disabled = !image || busy;
}

function showFile() {
    const file = selectedFiles[fileIndex];
    showImage(file ?? null);
    byId("file-name").textContent = file
        ? `${fileIndex + 1} de ${selectedFiles.length} · ${file.name}`
        : "";
    previous.hidden = next.hidden = selectedFiles.length < 2;
    previous.disabled = fileIndex === 0;
    next.disabled = fileIndex >= selectedFiles.length - 1;
    status.textContent = "";
    viewResult.hidden = true;
}

function closeCamera() {
    cameraRequest++;
    stopCamera(stream);
    stream = null;
    video.srcObject = null;
    capture.disabled = true;
}

async function switchMode(nextMode) {
    if (busy) return;
    if (unsavedCapture && !window.confirm("¿Descartar la captura sin evaluar?")) return;
    unsavedCapture = false;
    closeCamera();
    mode = nextMode;
    const isDigital = mode === "digital";
    digital.setAttribute("aria-pressed", isDigital);
    physical.setAttribute("aria-pressed", !isDigital);
    byId("file-panel").hidden = !isDigital;
    byId("camera-panel").hidden = isDigital;

    if (isDigital) {
        showFile();
        return;
    }

    showImage(null);
    previous.hidden = next.hidden = viewResult.hidden = true;
    status.textContent = "Iniciando la cámara…";
    const request = cameraRequest;
    try {
        const opened = await openCamera();
        if (request !== cameraRequest) {
            stopCamera(opened);
            return;
        }
        stream = opened;
        video.srcObject = stream;
        showImage(null);
        await video.play();
        if (request !== cameraRequest) return;
        capture.disabled = false;
        status.textContent = "";
    } catch (error) {
        if (request === cameraRequest) {
            closeCamera();
            showImage(null);
            status.textContent = error.name === "NotAllowedError"
                ? "Permite el acceso a la cámara para capturar una hoja."
                : error.message;
        }
    }
}

digital.addEventListener("click", () => switchMode("digital"));
physical.addEventListener("click", () => switchMode("physical"));
files.addEventListener("change", () => {
    selectedFiles = Array.from(files.files);
    fileIndex = 0;
    showFile();
});
previous.addEventListener("click", () => {
    fileIndex--;
    showFile();
});
next.addEventListener("click", () => {
    fileIndex++;
    showFile();
});
capture.addEventListener("click", async () => {
    const request = cameraRequest;
    try {
        const frame = await captureFrame(video);
        if (request !== cameraRequest || busy) return;
        unsavedCapture = true;
        showImage(frame);
        status.textContent = "";
        viewResult.hidden = true;
    } catch (error) {
        if (request === cameraRequest) status.textContent = error.message;
    }
});

verify.addEventListener("click", async () => {
    if (!image || busy) return;
    busy = true;
    const controls = [verify, digital, physical, files, capture, previous, next, byId("open-history")];
    const previousStates = controls.map(control => control.disabled);
    controls.forEach(control => { control.disabled = true; });
    status.textContent = "Evaluando la imagen…";
    viewResult.hidden = true;
    try {
        const { id, grade } = await submitImage(image);
        resultId = id;
        unsavedCapture = false;
        status.textContent = grade === null
            ? "Evaluación guardada. Hay preguntas por revisar antes de calcular la nota."
            : `Evaluación guardada. Calificación: ${grade.toFixed(2)} / 5.`;
        viewResult.hidden = false;
    } catch (error) {
        status.textContent = `No se pudo confirmar la evaluación de esta imagen. ${error.message}`;
    } finally {
        busy = false;
        controls.forEach((control, index) => { control.disabled = previousStates[index]; });
    }
});

function showWorkspace() {
    historyRequest?.abort();
    workspace.hidden = false;
    history.hidden = true;
    byId("open-workspace").setAttribute("aria-current", "page");
    byId("open-history").removeAttribute("aria-current");
}

function showHistory(selectedId = null) {
    if (busy) return;
    if (unsavedCapture && !window.confirm("¿Descartar la captura sin evaluar?")) return;
    if (mode === "physical") {
        unsavedCapture = false;
        switchMode("digital");
    }
    workspace.hidden = true;
    history.hidden = false;
    byId("open-history").setAttribute("aria-current", "page");
    byId("open-workspace").removeAttribute("aria-current");
    historyRequest?.abort();
    historyRequest = new AbortController();
    renderHistory(byId("history-entries"), byId("history-status"), historyRequest.signal, selectedId);
}

byId("open-workspace").addEventListener("click", showWorkspace);
byId("open-history").addEventListener("click", () => showHistory());
viewResult.addEventListener("click", () => showHistory(resultId));
window.addEventListener("pagehide", closeCamera);

const theme = byId("theme");
theme.addEventListener("click", () => {
    const root = document.documentElement;
    const light = root.dataset.modo !== "light";
    root.dataset.modo = light ? "light" : "dark";
    theme.textContent = light ? "Modo oscuro" : "Modo claro";
});
