import { loadHistory } from "./api.js";
import { createSavingsPanel } from "./savings.js";

const exportLink = document.getElementById("history-export");
const savingsPanel = document.getElementById("time-savings");
const updateSavings = savingsPanel ? createSavingsPanel(savingsPanel) : null;

const dateFormat = new Intl.DateTimeFormat("es-PA", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
});
const scoreFormat = new Intl.NumberFormat("es-PA", { maximumFractionDigits: 2 });

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
}

function sourceImage(url) {
    const link = element("a", "result-photo");
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener";
    const image = element("img", "result-photo-image");
    image.src = url;
    image.alt = "";
    image.loading = "lazy";
    const caption = element("span", "result-photo-caption", "Abrir imagen original");
    const arrow = element("span", "result-photo-arrow", "↗");
    arrow.setAttribute("aria-hidden", "true");
    caption.append(arrow);
    link.append(image, caption);
    return link;
}

function resultHeader(report) {
    const header = element("header", "result-header");
    const info = element("div", "result-overview");
    if (report.timestamp) {
        const date = new Date(report.timestamp);
        const formatted = Number.isNaN(date.getTime()) ? report.timestamp : dateFormat.format(date);
        const time = element("time", "result-date", formatted);
        time.dateTime = report.timestamp;
        info.append(time);
    }
    const total = report.questions.length;
    const correct = report.questions.filter(question => question.correct === true).length;
    const incorrect = report.questions.filter(question => question.correct === false).length;
    const pending = total - correct - incorrect;
    const title = total === 1 ? "1 pregunta" : `${total} preguntas`;
    info.append(element("h2", "result-title",
        `${title} ${pending ? "en el cuestionario" : total === 1 ? "evaluada" : "evaluadas"}`));
    if (report.intro) info.append(element("p", "result-intro", report.intro));
    const counts = element("div", "result-counts");
    counts.append(
        element("span", "result-badge is-correct", `${correct} ${correct === 1 ? "correcta" : "correctas"}`),
        element("span", "result-badge is-incorrect",
            `${incorrect} ${incorrect === 1 ? "incorrecta" : "incorrectas"}`),
    );
    if (pending) counts.append(element("span", "result-badge is-pending", `${pending} por revisar`));
    info.append(counts);
    header.append(info);
    if (report.grade) {
        const score = element("div", "result-score");
        const value = element("div", "result-score-value");
        value.append(
            element("strong", null, scoreFormat.format(report.grade.value)),
            element("span", null, `/ ${scoreFormat.format(report.grade.maximum)}`),
        );
        score.append(element("span", "result-score-label", "Calificación"), value);
        header.append(score);
    }
    return header;
}

function answerField(label, text, className = "result-answer") {
    const field = element("div", className);
    field.append(element("dt", null, label), element("dd", null, text || "Sin respuesta"));
    return field;
}

function questionCard(question, expanded) {
    const verdict = question.correct === null ? "Por revisar" : question.correct ? "Correcta" : "Incorrecta";
    const state = question.correct === null ? "is-pending" : question.correct ? "is-correct" : "is-incorrect";
    const card = element("details", `result-question ${state}`);
    card.open = expanded;
    const summary = element("summary", "result-question-summary");
    const heading = element("span", "result-question-heading");
    heading.append(
        element("span", "result-question-number", `Pregunta ${question.number}`),
        element("span", "result-question-text", question.question),
    );
    const badge = element("span", "result-badge result-verdict", verdict);
    const arrow = element("span", "result-chevron");
    arrow.setAttribute("aria-hidden", "true");
    summary.append(heading, badge, arrow);

    const content = element("div", "result-question-content");
    const answers = element("dl", "result-answers");
    const reference = answerField("Respuesta de referencia (IA)", question.reference, "result-answer reference-answer");
    for (const source of question.sources ?? []) {
        let url;
        try {
            url = new URL(source);
        } catch {
            continue;
        }
        if (url.protocol !== "https:" && url.protocol !== "http:") continue;
        const link = element("a", "result-source", `Fuente · ${url.hostname}`);
        link.href = url.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        reference.lastElementChild.append(link);
    }
    answers.append(answerField("Respuesta del estudiante", question.submitted), reference);
    content.append(answers);
    if (question.explanation) {
        const feedback = element("div", "result-feedback");
        feedback.append(
            element("p", "result-feedback-label", "Por qué"),
            element("p", "result-feedback-text", question.explanation),
        );
        content.append(feedback);
    }
    card.append(summary, content);
    return card;
}

function renderEntry(file) {
    const entry = element("article", "panel entry");
    const body = element("div", "result-body");
    if (file.image_url) {
        body.classList.add("with-image");
        body.append(sourceImage(file.image_url));
    }

    if (file.questions?.length) {
        entry.append(resultHeader(file));
        const questions = element("div", "result-questions");
        file.questions.forEach((question, index) => questions.append(questionCard(question, index === 0)));
        body.append(questions);
    } else {
        entry.append(element("h2", null, "Informe de evaluación"));
        body.append(element("pre", "result-raw", file.text));
    }
    entry.append(body);
    return entry;
}

export async function renderHistory(entries, status, signal, selectedId) {
    entries.replaceChildren();
    updateSavings?.([]);
    if (exportLink) exportLink.hidden = true;
    status.textContent = "Cargando resultados…";
    try {
        const { files } = await loadHistory();
        if (signal.aborted) return;
        status.textContent = files.length ? "" : "Todavía no hay evaluaciones.";
        const cards = files.map(renderEntry);
        entries.append(...cards);
        const structuredFiles = files.filter(file => Array.isArray(file.questions));
        updateSavings?.(structuredFiles);
        if (exportLink) exportLink.hidden = structuredFiles.length === 0;
        const selected = cards[files.findIndex(file => file.id === selectedId)];
        if (selected) {
            selected.tabIndex = -1;
            selected.focus();
        }
    } catch (error) {
        if (!signal.aborted) status.textContent = error.message;
    }
}
