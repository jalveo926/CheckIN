async function requestJSON(url, options) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => null);
    if (!response.ok || data === null) {
        throw new Error(data?.error ?? "No se pudo completar la solicitud.");
    }
    return data;
}

export function submitImage(image) {
    const body = new FormData();
    body.append("image", image, image.name ?? "captura.jpg");
    return requestJSON("/api/send-img", { method: "POST", body });
}

export function loadHistory() {
    return requestJSON("/api/get-historial-and-image-files");
}

export function gradeQuestion(reportId, number, points) {
    return requestJSON(`/api/history/${encodeURIComponent(reportId)}/questions/${number}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ points }),
    });
}
