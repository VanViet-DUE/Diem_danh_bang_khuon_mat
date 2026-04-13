const monitorCodeInput = document.getElementById("id_ma_sinh_vien_lop_truong");

if (monitorCodeInput && window.sectionFormConfig) {
    const formElement = monitorCodeInput.closest("form");
    let lookupBox = document.getElementById("monitor-lookup-result");
    let lookupValid = false;
    if (!lookupBox) {
        lookupBox = document.createElement("div");
        lookupBox.id = "monitor-lookup-result";
        lookupBox.className = "lookup-result";
        monitorCodeInput.insertAdjacentElement("afterend", lookupBox);
    }

    const renderResult = (message, state) => {
        lookupBox.textContent = message;
        lookupBox.className = `lookup-result ${state || ""}`.trim();
    };

    const lookupStudent = async () => {
        const code = monitorCodeInput.value.trim();
        if (!code) {
            lookupValid = false;
            renderResult("", "");
            return;
        }

        renderResult("Đang tra cứu sinh viên...", "pending");
        try {
            const response = await fetch(`${window.sectionFormConfig.lookupUrl}?ma_sinh_vien=${encodeURIComponent(code)}`);
            const data = await response.json();
            if (!response.ok) {
                lookupValid = false;
                renderResult(data.message || data.error || "Không tìm thấy sinh viên.", "error");
                return;
            }

            if (!data.has_account) {
                lookupValid = false;
                renderResult(`${data.student_name}. Sinh viên này chưa có tài khoản đăng nhập.`, "warning");
                return;
            }

            lookupValid = true;
            renderResult(`${data.student_name} (${data.student_code})`, "success");
        } catch (error) {
            lookupValid = false;
            renderResult("Không thể tra cứu sinh viên lúc này.", "error");
        }
    };

    monitorCodeInput.addEventListener("blur", lookupStudent);
    formElement?.addEventListener("submit", async (event) => {
        await lookupStudent();
        if (!lookupValid) {
            event.preventDefault();
            monitorCodeInput.focus();
        }
    });

    if (monitorCodeInput.value.trim()) {
        lookupStudent();
    }
}
