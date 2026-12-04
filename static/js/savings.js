const DEMO_SECONDS_PER_QUESTION = 15;
const number = new Intl.NumberFormat("es-PA", { maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("es-PA", { style: "percent", maximumFractionDigits: 1 });

export function estimateTime(questions, manualSecondsPerQuestion, processingSeconds) {
    const manual = questions * manualSecondsPerQuestion;
    const difference = manual - processingSeconds;
    return { manual, difference, rate: difference / manual };
}

function formatTime(seconds) {
    const rounded = Math.round(seconds * 10) / 10;
    if (rounded === 0 && seconds > 0) return "< 0.1 s";
    const minutes = Math.floor(rounded / 60);
    const remaining = Math.round((rounded - minutes * 60) * 10) / 10;
    if (minutes === 0) return `${number.format(remaining)} s`;
    return remaining ? `${number.format(minutes)} min ${number.format(remaining)} s` : `${number.format(minutes)} min`;
}

export function createSavingsPanel(panel) {
    const find = id => panel.querySelector(`#${id}`);
    const context = find("savings-context");
    const calculator = find("savings-calculator");
    const input = find("manual-seconds");
    const error = find("savings-error");
    const metrics = find("savings-metrics");
    const net = find("savings-net");
    const demo = panel.dataset.mode === "demo";
    let questionCount = 0;
    let processing = 0;

    find("savings-processing-label").textContent = demo ? "Procesamiento de ejemplo" : "OCR + IA medidos";

    function renderEstimate() {
        const secondsPerQuestion = input.valueAsNumber;
        const valid = input.validity.valid && Number.isFinite(secondsPerQuestion * questionCount);
        input.setAttribute("aria-invalid", String(!valid));
        error.hidden = valid;
        metrics.hidden = !valid;
        if (!valid) return;

        const { manual, difference, rate } = estimateTime(questionCount, secondsPerQuestion, processing);
        find("savings-manual").textContent = formatTime(manual);
        find("savings-processing").textContent = formatTime(processing);
        net.classList.toggle("extra-time", difference < 0);
        if (difference === 0) {
            net.textContent = "Sin diferencia";
        } else {
            const comparison = difference > 0 ? "menos" : "más";
            net.textContent = `${formatTime(Math.abs(difference))} ${comparison} (${percent.format(Math.abs(rate))})`;
        }
    }

    input.addEventListener("input", renderEstimate);
    return function update(files) {
        panel.hidden = files.length === 0;
        if (panel.hidden) return;

        const eligible = files.filter(file => file.questions.length > 0 && (demo
            ? file.demo
            : !file.demo && file.grade && Number.isFinite(file.processing_seconds) && file.processing_seconds >= 0));
        questionCount = eligible.reduce((total, file) => total + file.questions.length, 0);
        calculator.hidden = questionCount === 0;
        if (calculator.hidden) {
            context.textContent = "La próxima evaluación registrará los datos necesarios para calcular el ahorro.";
            return;
        }

        const questions = questionCount === 1 ? "1 pregunta" : `${questionCount} preguntas`;
        if (demo) {
            processing = questionCount * DEMO_SECONDS_PER_QUESTION;
            context.textContent = `Escenario de demostración con ${questions} y un supuesto de ${DEMO_SECONDS_PER_QUESTION} s de procesamiento por pregunta.`;
        } else {
            processing = eligible.reduce((total, file) => total + file.processing_seconds, 0);
            const evaluationCount = eligible.length === 1 ? "1 evaluación medida" : `${eligible.length} evaluaciones medidas`;
            context.textContent = `Cálculo basado en ${questions} de ${evaluationCount}. El tiempo de corrección manual es un supuesto editable.`;
        }
        renderEstimate();
    };
}
