# This is the main feature of this app

Farmer needs to know the potential for agriculture and crops.

Could you implement a feature where the user would have an option to open crop planning window popup (for selected heat map quadrant) where it would show sustainability
value for each crop in the list (biggest first). You should use the data from generated heat maps to calculate which crops would perform in what way (add color gradient
to show green for really good options and red for bad options, yellow in between).

If data for the heat map has not been generated and it would be used for crop planning, generate it...

Add small images for each crop in this popup to make it more presentable.

deactivate 2>/dev/null || true
source venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
python3 app.py
