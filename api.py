import os
import io
import tempfile
import sys
from flask import Flask, request, send_file, jsonify, render_template

# Ensure the 'src' directory is in the Python path so absolute internal imports like `from pixcellify.X` work
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), 'src')))

from convert import convert_pdf
from pixcellify.converter import PixcellifyConverter

app = Flask(__name__)

allowed_file_type = ["pdf", "jpeg", "jpg", "png"]

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/pdf-to-exl', methods=['POST'])
def pdf_to_excel():
    """
    Endpoint that takes a PDF file and returns the converted Excel file.
    """
    if 'file' not in request.files:
        return jsonify({'error': 'No file part in request'}), 400
    
    file = request.files['file']
    filename = file.filename
    if not filename:
        return jsonify({'error': 'No selected file'}), 400
        
    ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''
    if ext not in allowed_file_type:
        return jsonify({'error': f'Only {", ".join(allowed_file_type)} files are supported'}), 400

    try:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = os.path.join(temp_dir, filename)
            output_xlsx_path = os.path.join(temp_dir, 'output.xlsx')
            
            # Save uploaded file to temporary directory
            file.save(input_path)
            
            # Process conversion
            if ext == 'pdf':
                convert_pdf(input_path, output_path=output_xlsx_path, validate=False)
            else:
                converter = PixcellifyConverter()
                converter.convert(input_path, output_xlsx_path)
            
            if not os.path.exists(output_xlsx_path):
                return jsonify({'error': 'Conversion failed, no output file generated'}), 500
                
            # Read output file into memory so we can send it before the temp_dir is cleaned up
            with open(output_xlsx_path, 'rb') as f:
                data = io.BytesIO(f.read())
                
            return send_file(
                data,
                as_attachment=True,
                download_name=f"{os.path.splitext(filename)[0]}.xlsx",
                mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
            )
            
    except Exception as e:
        app.logger.error(f"Conversion error: {str(e)}")
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=8001)
