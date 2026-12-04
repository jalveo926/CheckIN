import { submitImage } from "./api.js";
import { captureFrame, openCamera, stopCamera } from "./camera.js";
import { removeSavedHistory, renderHistory } from "./history.js";

const byId = id => document.getElementById(id);
const workspace = byId("workspace");
const history = byId("history");
const historyEntries = byId("history-entries");
const historyStatus = byId("history-status");
const clearHistoryButton = byId("history-clear");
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
const evaluationCard = byId("evaluation-card");
const evaluationTitle = byId("evaluation-title");
const evaluationMessage = byId("evaluation-message");
const evaluationProgress = byId("evaluation-progress");
const progressFill = byId("evaluation-progress-fill");
const progressValue = byId("evaluation-progress-value");
const evaluationScore = byId("evaluation-score");
const evaluationGrade = byId("evaluation-grade");
const viewResult = byId("view-result");

let selectedFiles = [];
let fileIndex = 0;
let image = null;
let previewURL;
let stream;
let cameraRequest = 0;
let historyRequest;
let removingHistory = false;
let resultId;
let mode = "digital";
let unsavedCapture = false;
let busy = false;

function showEvaluation(state, title, message = "") {
    evaluationCard.dataset.state = state;
    evaluationCard.hidden = false;
    evaluationTitle.textContent = title;
    evaluationMessage.textContent = message;
    evaluationMessage.hidden = !message;
    evaluationProgress.hidden = state === "error";
    evaluationScore.hidden = true;
    viewResult.hidden = state !== "success";
}

function setEvaluationProgress(value) {
    evaluationProgress.setAttribute("aria-valuenow", String(value));
    progressFill.style.width = `${value}%`;
    progressValue.textContent = `${value} %`;
}

function showSavedEvaluation(grade, pendingCount) {
    const message = pendingCount === 1 ? "La nota es provisional. Hay 1 pregunta por revisar."
        : pendingCount > 1 ? `La nota es provisional. Hay ${pendingCount} preguntas por revisar.` : "";
    showEvaluation("success", "Evaluación guardada", message);
    if (grade !== null) {
        evaluationGrade.textContent = grade.toFixed(2);
        evaluationScore.hidden = false;
    }
}

function showImage(nextImage) {
    if (previewURL) URL.revokeObjectURL(previewURL);
    image = nextImage;
    resultId = null;
    evaluationCard.hidden = true;
    previewURL = image ? URL.createObjectURL(image) : null;
    if (previewURL) preview.src = previewURL;
    else preview.removeAttribute("src");
    preview.hidden = !image;
    video.hidden = Boolean(image) || !stream;
    byId("empty-preview").hidden = !preview.hidden || !video.hidden;
    verify.disabled = !image || busy || removingHistory;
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
    previous.hidden = next.hidden = true;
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
    } catch (error) {
        if (request === cameraRequest) status.textContent = error.message;
    }
});

verify.addEventListener("click", async () => {
    if (!image || busy || removingHistory) return;
    busy = true;
    const controls = [verify, digital, physical, files, capture, previous, next, byId("open-history")];
    const previousStates = controls.map(control => control.disabled);
    controls.forEach(control => { control.disabled = true; });
    status.textContent = "";
    resultId = null;
    setEvaluationProgress(8);
    showEvaluation("loading", "Evaluando la imagen", "Extrayendo las respuestas y preparando la calificación.");
    const started = performance.now();
    const progressTimer = setInterval(() => {
        const elapsed = performance.now() - started;
        // Slow down as the estimate approaches its ceiling while the server is still working.
        setEvaluationProgress(Math.round(94 - 86 * Math.exp(-elapsed / 8500)));
    }, 280);
    try {
        const { id, grade, pending_count: pendingCount } = await submitImage(image);
        const remaining = 450 - (performance.now() - started);
        if (remaining > 0) await new Promise(resolve => setTimeout(resolve, remaining));
        resultId = id;
        unsavedCapture = false;
        showSavedEvaluation(grade, pendingCount);
        setEvaluationProgress(100);
    } catch (error) {
        showEvaluation("error", "No se pudo completar la evaluación", error.message);
    } finally {
        clearInterval(progressTimer);
        busy = false;
        controls.forEach((control, index) => { control.disabled = previousStates[index]; });
    }
});

function showWorkspace() {
    if (!removingHistory) historyRequest?.abort();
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
    if (!removingHistory) refreshHistory(selectedId);
}

function refreshHistory(selectedId, message) {
    historyRequest?.abort();
    historyRequest = new AbortController();
    return renderHistory(historyEntries, historyStatus, historyRequest.signal, selectedId,
        (id, grade, pendingCount) => {
            if (id === resultId) showSavedEvaluation(grade, pendingCount);
        }, removeHistory, message);
}

async function removeHistory(reportId) {
    if (busy || removingHistory || history.hidden) return;
    const confirmation = reportId
        ? "¿Eliminar este informe y su imagen guardada? Esta acción es permanente."
        : "¿Eliminar todos los informes, calificaciones e imágenes guardados en el historial local? Esta acción es permanente.";
    if (!window.confirm(confirmation)) return;

    removingHistory = true;
    clearHistoryButton.disabled = true;
    historyEntries.inert = true;
    verify.disabled = true;
    historyRequest?.abort();
    historyStatus.textContent = reportId ? "Eliminando el informe…" : "Limpiando el historial local…";

    let removed = false;
    let message;
    try {
        const { deleted } = await removeSavedHistory(reportId);
        removed = true;
        message = reportId ? "Se eliminó el informe."
            : deleted ? "Se limpió el historial local." : "El historial local está vacío.";
    } catch (error) {
        message = error.message;
    }
    try {
        const remaining = await refreshHistory(null, message);
        const removedCurrent = removed && (!reportId || resultId === reportId);
        if (resultId && (removedCurrent || (remaining && !remaining.some(report => report.id === resultId)))) {
            resultId = null;
            evaluationCard.hidden = true;
            viewResult.hidden = true;
        }
        if (reportId && !history.hidden && document.activeElement === document.body) historyStatus.focus();
    } finally {
        removingHistory = false;
        clearHistoryButton.disabled = false;
        historyEntries.inert = false;
        verify.disabled = !image || busy;
    }
}

clearHistoryButton.addEventListener("click", () => removeHistory());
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
