const overlay = document.getElementById("member-overlay");
const openButton = document.getElementById("open-member-overlay-btn");
const closeButton = document.getElementById("close-member-overlay-btn");
const searchInput = document.getElementById("member-search-input");
const searchButton = document.getElementById("member-search-btn");
const statusBox = document.getElementById("member-search-status");
const resultsBox = document.getElementById("member-search-results");
const selectedList = document.getElementById("selected-member-list");
const hiddenIdsInput = document.getElementById("id_sinh_vien_ids");
const formElement = document.getElementById("member-overlay-form");

if (overlay && window.memberOverlayConfig) {
    const selectedStudents = new Map();

    const setStatus = (message, type = "") => {
        statusBox.textContent = message;
        statusBox.className = `lookup-result ${type}`.trim();
    };

    const syncHiddenInput = () => {
        hiddenIdsInput.value = JSON.stringify(Array.from(selectedStudents.keys()));
    };

    const renderSelectedStudents = () => {
        if (!selectedStudents.size) {
            selectedList.innerHTML = '<div class="selected-member-empty">Chưa chọn sinh viên nào.</div>';
            syncHiddenInput();
            return;
        }

        selectedList.innerHTML = "";
        selectedStudents.forEach((student) => {
            const item = document.createElement("div");
            item.className = "selected-member-item";
            item.innerHTML = `
                <div>
                    <strong>${student.ho_ten}</strong>
                    <span>${student.ma_sinh_vien}</span>
                </div>
                <button type="button" class="remove-selected-member">Bỏ</button>
            `;
            item.querySelector(".remove-selected-member")?.addEventListener("click", () => {
                selectedStudents.delete(student.id);
                renderSelectedStudents();
            });
            selectedList.appendChild(item);
        });
        syncHiddenInput();
    };

    const renderResults = (results) => {
        resultsBox.innerHTML = "";
        if (!results.length) {
            resultsBox.innerHTML = '<div class="member-result-empty">Không tìm thấy sinh viên phù hợp.</div>';
            return;
        }

        results.forEach((student) => {
            const card = document.createElement("label");
            card.className = `member-result-card ${student.da_co_trong_lop ? "disabled" : ""}`.trim();
            const checked = selectedStudents.has(student.id) ? "checked" : "";
            const disabled = student.da_co_trong_lop ? "disabled" : "";
            card.innerHTML = `
                <div class="member-result-main">
                    <input type="checkbox" value="${student.id}" ${checked} ${disabled}>
                    <div>
                        <strong>${student.ho_ten}</strong>
                        <span>${student.ma_sinh_vien}</span>
                        <small>${student.lop_hoc || "Chưa gán lớp"}</small>
                    </div>
                </div>
                <div class="member-result-state">
                    ${student.da_co_trong_lop ? "Đã có trong lớp" : "Có thể thêm"}
                </div>
            `;
            const checkbox = card.querySelector("input");
            checkbox?.addEventListener("change", () => {
                if (checkbox.checked) {
                    selectedStudents.set(student.id, student);
                } else {
                    selectedStudents.delete(student.id);
                }
                renderSelectedStudents();
            });
            resultsBox.appendChild(card);
        });
    };

    const searchStudents = async () => {
        const keyword = searchInput.value.trim();
        setStatus("Đang tìm kiếm sinh viên...", "pending");
        try {
            const response = await fetch(
                `${window.memberOverlayConfig.searchUrl}?lop_hoc_phan_id=${encodeURIComponent(window.memberOverlayConfig.sectionId)}&q=${encodeURIComponent(keyword)}`
            );
            const data = await response.json();
            if (!response.ok) {
                setStatus(data.error || "Không thể tìm kiếm sinh viên.", "error");
                resultsBox.innerHTML = "";
                return;
            }
            setStatus(`Tìm thấy ${data.results.length} sinh viên phù hợp.`, "success");
            renderResults(data.results);
        } catch (error) {
            setStatus("Không thể kết nối để tìm kiếm sinh viên.", "error");
            resultsBox.innerHTML = "";
        }
    };

    openButton?.addEventListener("click", () => {
        overlay.classList.remove("hidden");
        document.body.classList.add("overlay-open");
        searchInput?.focus();
    });

    closeButton?.addEventListener("click", () => {
        overlay.classList.add("hidden");
        document.body.classList.remove("overlay-open");
    });

    overlay.addEventListener("click", (event) => {
        if (event.target === overlay) {
            overlay.classList.add("hidden");
            document.body.classList.remove("overlay-open");
        }
    });

    searchButton?.addEventListener("click", searchStudents);
    searchInput?.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
            event.preventDefault();
            searchStudents();
        }
    });

    formElement?.addEventListener("submit", (event) => {
        syncHiddenInput();
        if (!selectedStudents.size) {
            event.preventDefault();
            setStatus("Vui lòng chọn ít nhất một sinh viên trước khi lưu.", "warning");
        }
    });

    renderSelectedStudents();
}
