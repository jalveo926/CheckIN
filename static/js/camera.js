export function openCamera() {
    if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error("La cámara requiere un navegador compatible y HTTPS o localhost.");
    }
    return navigator.mediaDevices.getUserMedia({ video: true });
}

export function stopCamera(stream) {
    stream?.getTracks().forEach(track => track.stop());
}

export function captureFrame(video) {
    if (!video.videoWidth || !video.videoHeight) {
        throw new Error("Espera a que la cámara esté lista.");
    }
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    canvas.getContext("2d").drawImage(video, 0, 0);
    return new Promise((resolve, reject) => {
        canvas.toBlob(
            blob => blob ? resolve(blob) : reject(new Error("No se pudo capturar la imagen.")),
            "image/jpeg",
            0.9,
        );
    });
}

