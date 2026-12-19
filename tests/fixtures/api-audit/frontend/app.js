// Fake frontend for the api_audit --client-dir check.
const API = "http://localhost:8000";

async function loadTasks() {
  const list = await fetch("/tasks");                      // defined: GET /tasks
  const one = await fetch(`/tasks/${id}`);                 // defined: GET /tasks/{id}
  const viaBase = await fetch(`${API}/tasks/${id}`);       // defined, through a base variable
  return [list, one, viaBase];
}

function createTask(title) {
  axios.post("/tasks", { title });                         // defined: POST /tasks
  return fetch("/tasks", { method: "POST", body: "{}" });  // defined: POST /tasks
}

function legacy() {
  fetch("/api/v2/legacy-tasks");                           // UNKNOWN path
}

function removeTask(id) {
  axios.delete("/tasks/1");                                // UNKNOWN: /tasks/{id} has no DELETE
}

function report() {
  const xhr = new XMLHttpRequest();
  xhr.open("GET", "/reports/daily");                       // UNKNOWN path
  return fetch("https://cdn.example.org/data.json");       // other host: not judged
}
