# Transaction System Debug/Fix Progress

## 1. ✅ Create TODO.md 
## 2. ✅ Add debug logging - app.py/database.py edited (imports, prints for upload/extract/save/DB)
## 3. [ ] Add JSON upload support
## 4. ✅ Ensure PDF dependencies (pdfplumber 0.11.4, PyMuPDF 1.27.2)

## 5. Create test files
- [ ] test_transactions.csv (standard, malformed)
- [ ] test_transactions.json

## 6. Test uploads
- [ ] curl CSV
- [ ] curl JSON  
- [ ] curl PDF -> check logs/DB

## 7. Verify end-to-end
- [ ] Frontend upload via app
- [ ] /api/bootstrap matches

## 8. Clean up logs, finalize
