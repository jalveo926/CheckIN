import { clearHistory, deleteReport, gradeQuestion, loadHistory, regenerateReference } from "./api.js";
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
const pendingChanges = new Map();
const verdictLabels = {
    correct: "Correcta",
    incorrect: "Incorrecta",
    partial: "Parcial",
    pending: "Por revisar",
};

function verdictFor(question) {
    if (question.correct === true || question.manual_points === 1) return "correct";
    if (question.correct === false || question.manual_points === 0) return "incorrect";
    return question.manual_points === 0.5 ? "partial" : "pending";
}

function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
}

function queueHistoryChange(reportId, action) {
    // Keep grade and reference updates in order within each report.
    const previous = pendingChanges.get(reportId) ?? Promise.resolve();
    const change = previous.catch(() => {}).then(action);
    pendingChanges.set(reportId, change);
    const clear = () => {
        if (pendingChanges.get(reportId) === change) pendingChanges.delete(reportId);
    };
    change.then(clear, clear);
    return change;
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

function resultHeader(report, onDelete) {
    const header = element("header", "result-header");
    const info = element("div", "result-overview");
    if (report.timestamp) {
        const date = new Date(report.timestamp);
        const formatted = Number.isNaN(date.getTime()) ? report.timestamp : dateFormat.format(date);
        const time = element("time", "result-date", formatted);
        time.dateTime = report.timestamp;
        info.append(time);
    }
    const total = report.questions?.length ?? 0;
    const countsByVerdict = { correct: 0, incorrect: 0, partial: 0, pending: 0 };
    for (const question of report.questions ?? []) countsByVerdict[verdictFor(question)]++;
    const { correct, incorrect, partial, pending } = countsByVerdict;
    const title = total === 1 ? "1 pregunta" : `${total} preguntas`;
    if (total) {
        info.append(element("h2", "result-title",
            `${title} ${pending ? "en el cuestionario" : total === 1 ? "evaluada" : "evaluadas"}`));
        if (report.intro) info.append(element("p", "result-intro", report.intro));
        const counts = element("div", "result-counts");
        counts.append(
            element("span", "result-badge is-correct", `${correct} ${correct === 1 ? "correcta" : "correctas"}`),
            element("span", "result-badge is-incorrect",
                `${incorrect} ${incorrect === 1 ? "incorrecta" : "incorrectas"}`),
        );
        if (partial) counts.append(element("span", "result-badge is-partial", `${partial} ${partial === 1 ? "parcial" : "parciales"}`));
        if (pending) counts.append(element("span", "result-badge is-pending", `${pending} por revisar`));
        info.append(counts);
    } else {
        info.append(element("h2", "result-title", "Informe de evaluación"));
    }
    header.append(info);
    const actions = element("div", "result-header-actions");
    if (total && report.grade) {
        const score = element("div", "result-score");
        const value = element("div", "result-score-value");
        value.append(
            element("strong", null, scoreFormat.format(report.grade.value)),
            element("span", null, `/ ${scoreFormat.format(report.grade.maximum)}`),
        );
        score.append(element("span", "result-score-label", pending ? "Calificación provisional" : "Calificación"), value);
        actions.append(score);
    }
    const remove = element("button", "result-delete", "Eliminar informe");
    remove.type = "button";
    remove.addEventListener("click", () => onDelete(report.id));
    actions.append(remove);
    header.append(actions);
    return header;
}

function answerField(label, text, className = "result-answer") {
    const field = element("div", className);
    field.append(element("dt", null, label), element("dd", null, text || "Sin respuesta"));
    return field;
}

function updateReference(value, question) {
    value.textContent = question.reference || "Sin referencia";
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
        value.append(link);
    }
}

function referenceField(question, report, feedbackLabel) {
    const field = element("div", "result-answer reference-answer");
    const value = element("div");
    const body = element("dd");
    updateReference(value, question);
    body.append(value);
    field.append(element("dt", null, "Respuesta de referencia (IA)"), body);
    if (report.demo) return field;

    const button = element("button", "result-reference-button", "Regenerar referencia");
    button.type = "button";
    button.setAttribute("aria-label", `Regenerar referencia de la pregunta ${question.number}`);
    const status = element("p", "result-review-status");
    status.setAttribute("role", "status");
    body.append(button, status);

    button.addEventListener("click", async () => {
        if (button.getAttribute("aria-disabled") === "true") return;
        button.setAttribute("aria-disabled", "true");
        status.classList.remove("is-error");
        status.textContent = "Regenerando referencia…";
        try {
            const { question: updated } = await queueHistoryChange(report.id,
                () => regenerateReference(report.id, question.number));
            question.reference = updated.reference;
            question.sources = updated.sources;
            question.reference_regenerated = updated.reference_regenerated;
            updateReference(value, question);
            feedbackLabel.textContent = "Observación de la evaluación original";
            status.textContent = "Referencia actualizada.";
        } catch (error) {
            status.classList.add("is-error");
            status.textContent = error.message;
        } finally {
            button.removeAttribute("aria-disabled");
        }
    });
    return field;
}

function reviewForm(question, reportId, onSaved) {
    const form = element("form", "result-review");
    const label = element("label", "result-review-label", "Calificación manual");
    const select = element("select", "result-review-select");
    select.id = `review-${reportId}-${question.number}`;
    label.htmlFor = select.id;
    for (const [value, text] of [[0, "Incorrecta · 0 puntos"], [0.5, "Parcial · 0.5 puntos"], [1, "Correcta · 1 punto"]]) {
        const option = element("option", null, text);
        option.value = value;
        select.append(option);
    }
    select.value = String(question.manual_points ?? 0.5);
    const note = element("p", "result-review-note");
    note.id = `${select.id}-note`;
    note.textContent = question.manual_points == null ? "Cuenta medio punto hasta que guardes la calificación." : "";
    note.hidden = !note.textContent;
    if (!note.hidden) select.setAttribute("aria-describedby", note.id);
    const button = element("button", "result-review-submit", "Guardar calificación");
    button.type = "submit";
    const controls = element("div", "result-review-controls");
    controls.append(select, button);
    const status = element("p", "result-review-status");
    status.setAttribute("role", "status");
    form.append(label, controls, note, status);

    let saving = false;
    form.addEventListener("submit", async event => {
        event.preventDefault();
        if (saving) return;
        saving = true;
        const points = Number(select.value);
        select.disabled = true;
        button.setAttribute("aria-disabled", "true");
        status.classList.remove("is-error");
        status.textContent = "Guardando calificación…";

        try {
            const result = await queueHistoryChange(reportId, () => gradeQuestion(reportId, question.number, points));
            onSaved(result);
            select.value = String(question.manual_points);
            note.hidden = true;
            select.removeAttribute("aria-describedby");
            const { value, maximum } = result.grade;
            status.textContent = `Calificación guardada. La nota es ${scoreFormat.format(value)} de ${scoreFormat.format(maximum)}.`;
        } catch (error) {
            status.classList.add("is-error");
            status.textContent = error.message;
        } finally {
            saving = false;
            select.disabled = false;
            button.removeAttribute("aria-disabled");
        }
    });
    return form;
}

function questionCard(question, expanded, report, onReview) {
    const verdict = verdictFor(question);
    const card = element("details", `result-question is-${verdict}`);
    card.open = expanded;
    const summary = element("summary", "result-question-summary");
    const heading = element("span", "result-question-heading");
    const number = element("span", "result-question-number",
        `Pregunta ${question.number}${question.manual_points == null ? "" : " · Revisada"}`);
    heading.append(number, element("span", "result-question-text", question.question));
    const badge = element("span", "result-badge result-verdict", verdictLabels[verdict]);
    const arrow = element("span", "result-chevron");
    arrow.setAttribute("aria-hidden", "true");
    summary.append(heading, badge, arrow);

    const content = element("div", "result-question-content");
    const answers = element("dl", "result-answers");
    const feedbackLabel = element("p", "result-feedback-label", question.reference_regenerated
        ? "Observación de la evaluación original" : question.correct === null ? "Observación de la IA" : "Por qué");
    answers.append(answerField("Respuesta del estudiante", question.submitted), referenceField(question, report, feedbackLabel));
    content.append(answers);
    if (question.explanation) {
        const feedback = element("div", "result-feedback");
        feedback.append(
            feedbackLabel,
            element("p", "result-feedback-text", question.explanation),
        );
        content.append(feedback);
    }
    if (question.correct === null) {
        content.append(reviewForm(question, report.id, result => {
            Object.assign(question, result.question);
            const updated = verdictFor(question);
            card.className = `result-question is-${updated}`;
            badge.textContent = verdictLabels[updated];
            number.textContent = `Pregunta ${question.number} · Revisada`;
            onReview(result.grade);
        }));
    }
    card.append(summary, content);
    return card;
}

function renderEntry(file, onReview, onDelete) {
    const entry = element("article", "panel entry");
    entry.append(resultHeader(file, onDelete));
    const body = element("div", "result-body");
    if (file.image_url) {
        body.classList.add("with-image");
        body.append(sourceImage(file.image_url));
    }

    if (file.questions?.length) {
        const questions = element("div", "result-questions");
        const firstExpanded = Math.max(0, file.questions.findIndex(question => verdictFor(question) === "pending"));
        const updateGrade = grade => {
            file.grade = grade;
            entry.firstElementChild.replaceWith(resultHeader(file, onDelete));
            onReview(file.id, grade.value, file.questions.filter(question => verdictFor(question) === "pending").length);
        };
        file.questions.forEach((question, index) => {
            questions.append(questionCard(question, index === firstExpanded, file, updateGrade));
        });
        body.append(questions);
    } else {
        body.append(element("pre", "result-raw", file.text));
    }
    entry.append(body);
    return entry;
}

export async function removeSavedHistory(reportId) {
    await Promise.allSettled(pendingChanges.values());
    return reportId ? deleteReport(reportId) : clearHistory();
}

export async function renderHistory(entries, status, signal, selectedId, onReview, onDelete, message = "") {
    entries.replaceChildren();
    updateSavings?.([]);
    if (exportLink) exportLink.hidden = true;
    status.textContent = "Cargando resultados…";
    try {
        await Promise.allSettled(pendingChanges.values());
        if (signal.aborted) return;
        const { files } = await loadHistory();
        if (signal.aborted) return;
        status.textContent = message || (files.length ? "" : "Todavía no hay evaluaciones.");
        const cards = files.map(file => renderEntry(file, onReview, onDelete));
        entries.append(...cards);
        const structuredFiles = files.filter(file => Array.isArray(file.questions));
        updateSavings?.(structuredFiles);
        if (exportLink) exportLink.hidden = structuredFiles.length === 0;
        const selected = cards[files.findIndex(file => file.id === selectedId)];
        if (selected) {
            selected.tabIndex = -1;
            selected.focus();
        }
        return files;
    } catch (error) {
        if (!signal.aborted) status.textContent = [message, error.message].filter(Boolean).join(" ");
    }
}
