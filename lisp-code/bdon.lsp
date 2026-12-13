;;; ===========================================================================
;;; bdon.lsp  -  Block dong doi MAT BANG / MAT DUNG (Visibility)
;;;
;;; Lenh:
;;;   BDON     Tao 1 block dong EHB_<KEY>_DB tu 2 block co san EHB_<KEY>_MB va _MD.
;;;   BDONKT   Chi KIEM TRA thu vien (khong tao gi): doi tuong nguon con dung cho,
;;;            ten block moi co bi trung khong.
;;;   BDONTV   Tao ca thu vien: voi moi module trong *EHB-TV-DS*, chep (copy) cac
;;;            doi tuong nguon trong Model thanh block EHB_<KEY>_MB / _MD, roi tao
;;;            block dong EHB_<KEY>_DB nhu BDON.
;;;
;;; Nguyen tac: khong sua, khong xoa, khong di chuyen doi tuong / block nguon (chi chep);
;;; khong ghi de block da co; lam theo dung thu tu trong *EHB-TV-DS*.
;;;
;;; *EHB-TV-DS* la du lieu rieng cua tung ban ve, nap tu file khac, dang:
;;;   (setq *EHB-TV-DS*
;;;     '(("KEY" "ten" (x y goc-MB) (x y goc-MD)
;;;        (("handle" "LOAI" x y ten-block-hoac-nil) ...)   ; doi tuong mat bang
;;;        (("handle" "LOAI" x y ten-block-hoac-nil) ...))  ; doi tuong mat dung
;;;       ...))
;;;   x y = diem 10 cua doi tuong luc lap du lieu (lech qua 1 don vi -> bo qua module).
;;;   ten-block "*U" = block dong (ten an danh), nil = khong kiem ten.
;;; Goc MB = goc chen cua block mat bang, goc MD = goc chen cua block mat dung (WCS).
;;; ===========================================================================

(vl-load-com)

;;; --- Phan BDON: giu nguyen van tu block_dong.py (LENH_LISP) ---
(defun ehb:xong ()
  (while (> (getvar "CMDACTIVE") 0) (command ""))
)
(defun ehb:la-dong (ten / b)
  (vl-load-com)
  (setq b (vl-catch-all-apply 'vla-item
            (list (vla-get-blocks (vla-get-activedocument (vlax-get-acad-object))) ten)))
  (and (not (vl-catch-all-error-p b))
       (= (vla-get-isdynamicblock b) :vlax-true))
)
(defun ehb:tao-db (mb md db ttb ttd / e1 e2 old)
  (cond
    ((not (tblsearch "BLOCK" mb)) (list db "thieu_block" mb))
    ((not (tblsearch "BLOCK" md)) (list db "thieu_block" md))
    ((tblsearch "BLOCK" db) (list db "da_co" (if (ehb:la-dong db) "dong" "thuong")))
    ((= (getvar "BLOCKEDITOR") 1) (list db "dang_mo_block_editor" ""))
    (t
      (entmake (list '(0 . "BLOCK") (cons 2 db) '(70 . 0) '(10 0.0 0.0 0.0)))
      (entmake '((0 . "ENDBLK")))
      (if (not (tblsearch "BLOCK" db))
        (list db "khong_tao_duoc" "")
        (progn
          (setq old (getvar "CMDECHO"))
          (setvar "CMDECHO" 0)
          (command "_.-BEDIT" db) (ehb:xong)
          (command "_.-INSERT" mb '(0.0 0.0 0.0) 1.0 1.0 0.0) (ehb:xong)
          (setq e1 (entlast))
          (command "_.-INSERT" md '(0.0 0.0 0.0) 1.0 1.0 0.0) (ehb:xong)
          (setq e2 (entlast))
          (command "_.BPARAMETER" "_V" '(0.0 0.0 0.0)) (ehb:xong)
          (command "_.-BVSTATE" "_N" ttb "_H") (ehb:xong)
          (command "_.BVSHOW" e1 "" "_C") (ehb:xong)
          (command "_.-BVSTATE" "_N" ttd "_H") (ehb:xong)
          (command "_.BVSHOW" e2 "" "_C") (ehb:xong)
          (command "_.-BVSTATE" "_S" ttb) (ehb:xong)
          (command "_.-BVSTATE" "_D" "VisibilityState0") (ehb:xong)
          (command "_.BSAVE") (ehb:xong)
          (command "_.BCLOSE") (ehb:xong)
          (if (= (getvar "BLOCKEDITOR") 1) (progn (command "_.BCLOSE" "_D") (ehb:xong)))
          (setvar "CMDECHO" old)
          (list db (if (ehb:la-dong db) "da_tao" "chua_thanh_dong") "")
        )
      )
    )
  )
)
(defun ehb:tao-ds (ds ttb ttd)
  (mapcar '(lambda (x) (ehb:tao-db (car x) (cadr x) (caddr x) ttb ttd)) ds)
)
(defun c:BDON ( / ten)
  (setq ten (getstring "\nTen block mat bang (vd EHB_TD_MB): "))
  (if (and ten (wcmatch (strcase ten) "*_MB"))
    (princ (ehb:tao-db ten
                       (strcat (substr ten 1 (- (strlen ten) 3)) "_MD")
                       (strcat (substr ten 1 (- (strlen ten) 3)) "_DB")
                       "MAT BANG" "MAT DUNG"))
    (princ "\nTen block phai ket thuc bang _MB.")
  )
  (princ)
)
(princ "\nLenh BDON: tao block dong doi mat bang / mat dung.")
(princ)

;;; --- Phan thu vien (BDONTV / BDONKT) ---
(defun ehb:doc () (vla-get-activedocument (vlax-get-acad-object)))

(defun ehb:co-block (ten)
  (if (tblsearch "BLOCK" ten) T nil)
)

;;; Kiem 1 doi tuong nguon. it = ("handle" "LOAI" x y ten) -> (ename nil) hoac (nil "ly do")
(defun ehb:kiem-dt (it / e ed p ten tab)
  (setq e (handent (car it)))
  (cond
    ((null e) (list nil (strcat (car it) " khong ton tai")))
    ((null (setq ed (entget e))) (list nil (strcat (car it) " da bi xoa")))
    ((/= (cdr (assoc 0 ed)) (cadr it))
     (list nil (strcat (car it) " la " (cdr (assoc 0 ed)) ", can " (cadr it))))
    ((progn
       (setq tab (cdr (assoc 410 ed)))
       (if tab (/= (strcase tab) "MODEL") (= (cdr (assoc 67 ed)) 1)))
     (list nil (strcat (car it) " khong nam trong Model")))
    ((progn
       (setq p (cdr (assoc 10 ed)))
       (or (null p)
           (> (abs (- (car p) (caddr it))) 1.0)
           (> (abs (- (cadr p) (cadddr it))) 1.0)))
     (list nil (strcat (car it) " da bi di chuyen")))
    ((and (setq ten (nth 4 it))
          (not (if (= ten "*U")
                 (wcmatch (cdr (assoc 2 ed)) "`*U*")
                 (= (strcase (cdr (assoc 2 ed))) (strcase ten)))))
     (list nil (strcat (car it) " khong phai block " ten)))
    (t (list e nil))
  )
)

;;; Kiem ca danh sach -> (list ds-ename loi-dau-tien-hoac-nil)
(defun ehb:kiem-ds (ds / ok loi r)
  (foreach it ds
    (setq r (ehb:kiem-dt it))
    (if (car r)
      (setq ok (cons (car r) ok))
      (if (null loi) (setq loi (cadr r))))
  )
  (list (reverse ok) loi)
)

;;; Danh dau block do BDONTV tao (XData), de chay lai thi dung lai, khong tao trung.
(defun ehb:gan-dau (blk)
  (if (not (tblsearch "APPID" "EHB_THUVIEN")) (regapp "EHB_THUVIEN"))
  (vla-SetXData blk
    (vlax-make-variant
      (vlax-safearray-fill (vlax-make-safearray vlax-vbInteger '(0 . 1)) '(1001 1000)))
    (vlax-make-variant
      (vlax-safearray-fill (vlax-make-safearray vlax-vbVariant '(0 . 1))
                           (list (vlax-make-variant "EHB_THUVIEN") (vlax-make-variant "BDONTV")))))
)

(defun ehb:co-dau (ten / b typ val)
  (setq b (vl-catch-all-apply 'vla-item (list (vla-get-Blocks (ehb:doc)) ten)))
  (and (not (vl-catch-all-error-p b))
       (not (vl-catch-all-error-p (vl-catch-all-apply 'vla-GetXData (list b "EHB_THUVIEN" 'typ 'val))))
       typ
       T)
)

;;; Tao block moi 'ten', goc chen 'goc' (WCS), CHEP cac doi tuong ds-e vao. Doi tuong goc giu nguyen.
(defun ehb:tao-blk (ten goc ds-e / doc blk arr kq)
  (setq doc (ehb:doc))
  (setq blk (vl-catch-all-apply 'vla-Add
              (list (vla-get-Blocks doc) (vlax-3d-point (list (car goc) (cadr goc) 0.0)) ten)))
  (cond
    ((vl-catch-all-error-p blk) nil)
    (t
      (setq arr (vlax-make-safearray vlax-vbObject (cons 0 (1- (length ds-e)))))
      (vlax-safearray-fill arr (mapcar 'vlax-ename->vla-object ds-e))
      (setq kq (vl-catch-all-apply 'vla-CopyObjects (list doc (vlax-make-variant arr) blk)))
      (if (vl-catch-all-error-p kq)
        (progn (vl-catch-all-apply 'vla-Delete (list blk)) nil)
        (progn (ehb:gan-dau blk) blk)))
  )
)

;;; 1 module -> (list ten-DB ket-qua chi-tiet)
(defun ehb:mot-module (m chi-kiem / key mb md db kmb kmd)
  (setq key (car m)
        mb (strcat "EHB_" key "_MB")
        md (strcat "EHB_" key "_MD")
        db (strcat "EHB_" key "_DB"))
  (cond
    ((ehb:co-block db) (list db "da_co" (if (ehb:la-dong db) "dong" "thuong")))
    ((and (ehb:co-block mb) (not (ehb:co-dau mb))) (list db "trung_ten" mb))
    ((and (ehb:co-block md) (not (ehb:co-dau md))) (list db "trung_ten" md))
    ((cadr (setq kmb (if (ehb:co-block mb) (list nil nil) (ehb:kiem-ds (nth 4 m)))))
     (list db "nguon_lech" (strcat "MB: " (cadr kmb))))
    ((cadr (setq kmd (if (ehb:co-block md) (list nil nil) (ehb:kiem-ds (nth 5 m)))))
     (list db "nguon_lech" (strcat "MD: " (cadr kmd))))
    (chi-kiem (list db "san_sang" ""))
    ((and (not (ehb:co-block mb)) (null (ehb:tao-blk mb (nth 2 m) (car kmb))))
     (list db "khong_chep_duoc" mb))
    ((and (not (ehb:co-block md)) (null (ehb:tao-blk md (nth 3 m) (car kmd))))
     (list db "khong_chep_duoc" md))
    (t (ehb:tao-db mb md db "MAT BANG" "MAT DUNG"))
  )
)

(defun ehb:chay-tv (chi-kiem / kq dem)
  (cond
    ((or (not (boundp '*EHB-TV-DS*)) (null *EHB-TV-DS*))
     (princ "\nChua nap du lieu thu vien (*EHB-TV-DS*). APPLOAD file du lieu truoc."))
    ((= (getvar "BLOCKEDITOR") 1) (princ "\nBlock Editor dang mo: dong lai roi chay lai."))
    (t
      (setq kq (mapcar '(lambda (m) (ehb:mot-module m chi-kiem)) *EHB-TV-DS*))
      (foreach r kq
        (princ (strcat "\n" (car r) "  " (cadr r)
                       (if (and (caddr r) (/= (caddr r) "")) (strcat "  " (caddr r)) ""))))
      (setq dem (length (vl-remove-if-not
                          '(lambda (r) (member (cadr r) (if chi-kiem '("san_sang") '("da_tao"))))
                          kq)))
      (princ (strcat "\n--- " (itoa dem) "/" (itoa (length kq))
                     (if chi-kiem " module san sang tao." " block dong da tao.")))
      (setq *EHB-TV-KQ* kq))
  )
  (princ)
)

(defun c:BDONKT () (ehb:chay-tv T))
(defun c:BDONTV () (ehb:chay-tv nil))
(princ "\nLenh BDONKT: kiem tra thu vien.  BDONTV: tao ca thu vien block dong.")
(princ)
