document.getElementById("check-secret").addEventListener("click", async () => {
  const result = document.getElementById("result");
  result.textContent = "Checking...";

  try {
    const response = await fetch("/api/secret-check");
    const data = await response.json();
    result.textContent = data.message;
  } catch (error) {
    result.textContent = "Could not reach the backend.";
  }
});
