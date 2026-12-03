;;; ===========================================================================
;;; claude.lsp  -  Goi Claude ngay trong AutoCAD (ban day du, khong phai LT)
;;;
;;; Lenh:
;;;   CLAUDE      Go yeu cau, Claude ve vao ban ve dang mo.
;;;               Neu chon doi tuong truoc khi go CLAUDE, Claude biet cac doi tuong do.
;;;   CLAUDEMOI   Bat dau cuoc hoi thoai moi (Claude quen cac yeu cau truoc).
;;;   CLAUDELOG   Mo nhat ky (log) de xem Claude da lam gi / bao loi gi.
;;;   CLAUDEPY    Chon lai duong dan python.exe cua bo MCP-autocad.
;;;
;;; Can: da chay cai-dat.bat trong thu muc MCP-autocad (cai Python + API key).
;;; Moi thao tac ve cua mot lan CLAUDE la mot nhom undo: go U mot lan de huy.
;;; ===========================================================================

(vl-load-com)

(setq *claude-reg-key* "HKEY_CURRENT_USER\\Software\\AutoCAD-MCP")

;;; Thu muc tam dung chung voi phan Python (%TEMP%\autocad-claude)
(defun claude:workdir (/ dir)
  (setq dir (strcat (getenv "TEMP") "\\autocad-claude"))
  (if (not (vl-file-directory-p dir)) (vl-mkdir dir))
  dir
)

;;; Tim python.exe: registry (do cai-dat.bat ghi) -> canh file claude.lsp -> hoi nguoi dung
(defun claude:python (/ py lsp root)
  (setq py (vl-registry-read *claude-reg-key* "Python"))
  (if (and py (findfile py))
    py
    (progn
      (setq lsp (findfile "claude.lsp"))
      (if lsp
        (progn
          ;; ...\MCP-autocad\lisp-code\claude.lsp -> ...\MCP-autocad\.venv\Scripts\python.exe
          (setq root (vl-filename-directory (vl-filename-directory lsp)))
          (setq py (strcat root "\\.venv\\Scripts\\python.exe"))
        )
      )
      (if (and py (findfile py))
        (progn (vl-registry-write *claude-reg-key* "Python" py) py)
        (claude:ask-python)
      )
    )
  )
)

(defun claude:ask-python (/ py)
  (princ "\nChua tim thay python.exe cua MCP-autocad. Hay chon file ...\\MCP-autocad\\.venv\\Scripts\\python.exe")
  (setq py (getfiled "Chon python.exe trong MCP-autocad\\.venv\\Scripts" "" "exe" 0))
  (if py (vl-registry-write *claude-reg-key* "Python" py))
  py
)

;;; Ghi file yeu cau: dong 1 "HANDLES: ...", sau do la noi dung yeu cau.
;;; AutoCAD 2021+ ghi UTF-8 (giu dau tieng Viet); ban cu hon ghi theo bang ma Windows.
(defun claude:write-request (path text handles / f)
  (setq f (vl-catch-all-apply 'open (list path "w" "utf8")))
  (if (or (vl-catch-all-error-p f) (null f))
    (setq f (open path "w"))
  )
  (if f
    (progn
      (write-line (strcat "HANDLES: " handles) f)
      (write-line text f)
      (close f)
      T
    )
  )
)

;;; Handle cua cac doi tuong dang duoc chon (chon truoc roi moi go lenh)
(defun claude:selected-handles (/ ss i out)
  (setq out "")
  (if (setq ss (ssget "_I"))
    (progn
      (setq i 0)
      (repeat (min (sslength ss) 200)
        (setq out (strcat out (if (= out "") "" ",")
                          (cdr (assoc 5 (entget (ssname ss i))))))
        (setq i (1+ i))
      )
      (sssetfirst nil nil)
    )
  )
  out
)

;;; Chay python khong cho (AutoCAD phai ranh de nhan lenh ve qua COM)
(defun claude:run (args / py shell cmd show)
  (if (setq py (claude:python))
    (progn
      ;; 7 = cua so thu nho, khong lay focus. Dat (setq *claude-show-console* T) de thay cua so.
      (setq show (if *claude-show-console* 1 7))
      (setq cmd (strcat "\"" py "\" -m autocad_mcp.ask_claude " args))
      (setq shell (vlax-create-object "WScript.Shell"))
      (vlax-invoke-method shell 'Run cmd show :vlax-false)
      (vlax-release-object shell)
      T
    )
    (progn (princ "\nClaude: khong tim thay python.exe, huy lenh.") nil)
  )
)

(defun claude:busy-p (/ lock)
  (setq lock (strcat (claude:workdir) "\\running.lock"))
  (and (findfile lock)
       (progn
         (initget "Co Khong")
         (/= (getkword "\nClaude dang xu ly yeu cau truoc. Van gui them? [Co/Khong] <Khong>: ") "Co")
       )
  )
)

(defun c:CLAUDE (/ handles text req)
  (setq handles (claude:selected-handles))
  (cond
    ((claude:busy-p) (princ "\nDa huy."))
    (T
     (if (/= handles "")
       (princ (strcat "\nClaude se biet " (itoa (1+ (length (vl-remove-if-not '(lambda (c) (= c 44)) (vl-string->list handles))))) " doi tuong dang chon."))
     )
     (setq text (getstring T "\nHoi Claude (Enter de huy): "))
     (if (and text (/= (vl-string-trim " " text) ""))
       (progn
         (setq req (strcat (claude:workdir) "\\request.txt"))
         (if (claude:write-request req text handles)
           (if (claude:run (strcat "--request \"" req "\""))
             (princ "\nDa gui cho Claude. Ket qua se hien o dong lenh, ban van lam viec binh thuong.")
           )
           (princ "\nClaude: khong ghi duoc file yeu cau.")
         )
       )
       (princ "\nDa huy.")
     )
    )
  )
  (princ)
)

(defun c:CLAUDEMOI ()
  (if (claude:run "--new")
    (princ "\nClaude: se bat dau cuoc hoi thoai moi.")
  )
  (princ)
)

(defun c:CLAUDELOG (/ log)
  (setq log (strcat (claude:workdir) "\\claude-log.txt"))
  (if (findfile log)
    (startapp "notepad.exe" (strcat "\"" log "\""))
    (princ "\nChua co nhat ky.")
  )
  (princ)
)

(defun c:CLAUDEPY ()
  (claude:ask-python)
  (princ)
)

(princ "\nDa nap claude.lsp: go CLAUDE de hoi Claude, CLAUDEMOI de bat dau lai, CLAUDELOG de xem nhat ky.")
(princ)
