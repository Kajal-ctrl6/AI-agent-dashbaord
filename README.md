# BI Agent: AI-Powered Dashboard Builder

**Turn your Excel and CSV data into professional Power BI dashboards with the help of AI.**

BI Agent is an AI-powered application that helps users create interactive dashboards from Excel and CSV files. Users can upload their data, describe the dashboard they need in simple English, view a live preview, and generate a **real, editable Power BI project (.pbip)** that can be opened in Power BI Desktop.

![Preview screen](docs/preview.png)

---

## <u>What Does BI Agent Do?</u>

BI Agent makes dashboard creation easier by automating data preparation, analysis, visualisation, and Power BI project generation.

| Step | Feature | Description |
|---|---|---|
| 1 | Upload Data | Upload Excel or CSV files with one or multiple sheets. The application identifies data types, missing values, duplicates, and other data-quality issues. |
| 2 | Describe Dashboard | Generate a dashboard automatically or enter your requirements in simple English. |
| 3 | Review the Plan | Edit KPIs, DAX measures, charts, slicers, filters, layouts, and colours before generating the dashboard. |
| 4 | Preview and Edit | View the dashboard, test slicers, and make changes using simple text instructions. |
| 5 | Export to Power BI | Generate an editable Power BI project containing the data model, DAX measures, calendar table, visuals, filters, and theme. |

The application also provides additional exports, including prepared Excel data, DAX measures, JSON specifications, data-quality reports, and analysis summaries.

---

## <u>How to Install and Run on Windows</u>

### System Requirements

- Python 3.12 or newer.
- Power BI Desktop (free, available from the Microsoft Store).
- Internet connection for the initial installation.

### Installation Steps

1. Download the project ZIP file and extract it.
2. Open the extracted project folder.
3. Double-click **Start BI Agent.bat**.
4. The application will automatically install the required packages. This may take a few minutes.
5. Once installation is complete, the application will open in your web browser.

**Important:** Keep the black command window open while using the application.

If Windows displays a security warning saying "Windows protected your PC", select **More info → Run anyway**.

### Manual Installation (Windows, macOS, and Linux)

If you prefer to start the application manually, open your terminal and run:

```bash
python -m venv .venv
```

Activate the virtual environment:

```bash
# Windows
.venv\Scripts\activate

# macOS / Linux
source .venv/bin/activate
```

Install the required packages:

```bash
pip install -r requirements.txt
```

Start the application:

```bash
streamlit run app.py
```

---

## <u>Create Your First Dashboard in Two Minutes</u>

Follow these simple steps to create your first dashboard.

**Step 1: Open the Application**

Select **New Dashboard** and choose the sample **Sales Orders** file. Click Continue.

**Step 2: Select the Sales Example**

Click **Sales Example** to load the sample dashboard description.

Example prompt:

> Create a professional sales dashboard showing total revenue, profit margin, monthly sales trends, regional performance, and the top 10 products. Add slicers for year, region, and category. Use a black and emerald green theme.

Click **Create the Plan**.

**Step 3: Review the Dashboard Plan**

Check the suggested KPIs, charts, calculations, filters, and layout. Make changes if required.

**Step 4: Preview Your Dashboard**

Click **Preview Dashboard** and test the available slicers. You can also change the dashboard using text instructions.

**Step 5: Export to Power BI**

Select **Export to Power BI** and then **Generate Power BI Project**.

**Step 6: Open in Power BI Desktop**

Click **Open in Power BI Desktop**. When the project opens, click **Refresh Now** in the yellow notification bar to load the visuals.

To save the report as a single file, select **File → Save As** and choose the Power BI file format (.pbix).

---

## <u>How to Write Effective Dashboard Descriptions</u>

For the best results, especially when you are not using an OpenAI API key, write your requirements as clear lists.

### Example Dashboard Description

```yaml
Create a sales performance dashboard
with a professional dark green theme.

KPIs:
- Total Sales
- Profit Margin
- Year-over-Year Sales Growth

Charts:
- Monthly sales trend as a line chart
- Sales by category as a donut chart
- Top 10 products by profit

Slicers:
- Year
- Region

Filters:
- Show only North and South regions.
```

The application checks whether your uploaded data contains the columns required for the dashboard.

If a requested calculation or chart cannot be created, it explains the reason and identifies the columns that may be needed. If a description matches multiple columns, the application asks for clarification instead of making an incorrect selection.

### Examples of Dashboard Changes

You can improve your dashboard by typing instructions such as:

- Change the donut chart to a bar chart.
- Move the slicers to the left side.
- Add a Year-over-Year Growth KPI.
- Change the theme to dark blue.
- Show only the top 5 products.
- Add a monthly profit trend.
- Remove the pie chart.
- Make the KPI cards smaller.
- Add a customer segmentation chart.
- Show only data from 2024.
- Rename Total Sales to Revenue.

---

## <u>Optional: OpenAI Integration</u>

BI Agent works without an OpenAI API key. However, connecting an API key helps the application understand longer and more detailed dashboard descriptions.

### How to Connect OpenAI

1. Copy the `.env.example` file.
2. Rename the copied file to `.env`.
3. Open it using Notepad.
4. Add your API key after `OPENAI_API_KEY=`.

Example:

```env
OPENAI_API_KEY=your_api_key_here
```

5. Close the application and restart it.
6. Open **Settings** and use the connection test button.

### Data Privacy

The application is designed to protect your uploaded data.

- Only column names, data types, and statistics are sent to OpenAI.
- Actual data rows are never sent.
- Columns that may contain personal information, such as names, email addresses, and phone numbers, are not sent with example values.
- AI-generated suggestions must follow a fixed structure and pass validation checks.
- AI-generated output is never executed as code.

---

## <u>Optional: Publish to Power BI Service</u>

Publishing your dashboard to Power BI Service is optional. You do not need a Power BI Pro licence to create and use reports locally in Power BI Desktop.

The easiest way to publish a report is:

**Power BI Desktop → Home → Publish**

You can also publish directly through the application using a Microsoft Fabric access token.

For example, you can obtain a token using:

```bash
az account get-access-token --resource https://api.fabric.microsoft.com
```

Add the token to your `.env` file:

```env
POWERBI_ACCESS_TOKEN=your_access_token_here
```

The application displays only workspaces where your account has permission to create content and asks for confirmation before publishing.

After publishing, open the semantic model in your workspace and refresh it once.

---

## <u>How Does It Work?</u>

BI Agent follows a step-by-step process to convert raw data into an interactive Power BI project.

### Application Workflow

```text
Excel / CSV File
       |
       ▼
   Data Profiling
       |
       ▼
 Dashboard Draft
   (AI or Rules)
       |
       ▼
    Validation
       |
       ▼
 Dashboard Specification
       |
       ▼
 Interactive Preview
       |
       ▼
 User Changes and Refinements
       |
       ▼
 Power BI Project Generation
       |
       ▼
     PBIP Export
```

Users can modify their dashboard during the preview stage. These changes update the dashboard specification before the final Power BI project is generated.

The application uses structured Pydantic models to pass information between its agents instead of relying on unstructured text.

The preview calculates KPIs in Python using the same definitions as the DAX measures. Generated Power BI files are also checked against Microsoft's published schemas, and every field used by a visual must exist in the data model.

### Project Folder Structure

| Folder | Description |
|---|---|
| `agents/` | Handles data profiling, analysis, KPI generation, DAX, chart selection, design, and validation. |
| `dashboard/` | Contains dashboard specifications, layouts, and previews. |
| `powerbi/` | Contains Power BI data models, reports, themes, DAX, validation, and publishing features. |
| `ui/` and `app.py` | Manage the application screens and main application. |
| `utils/` | Handles file reading, data preparation, OpenAI integration, history, and reports. |
| `data/` | Stores sample files, user projects, and exported files. |
| `tests/` | Contains automated tests for the application. |

### Project Testing

To install development requirements and run the tests:

```bash
pip install -r requirements-dev.txt
pytest
```

Your uploaded files are copied into `data/projects`, allowing you to reopen previous projects. You can also delete stored projects through **Dashboard History**.

Your data stays on your computer unless you configure an external API key or publishing token.

---

## <u>Tools and Technologies Used</u>

The application uses the following technologies:

| Area | Technology | Purpose |
|---|---|---|
| Programming Language | Python 3.13 (Python 3.12 also supported) | Main application development. |
| User Interface | Streamlit, Custom CSS | Creates the application screens and dashboard workflow. |
| Data Processing | Pandas, NumPy | Reads, analyses, and prepares datasets. |
| Excel Processing | OpenPyXL, xlrd | Reads and writes Excel files. |
| Data Visualisation | Plotly | Creates interactive dashboard charts and previews. |
| Text Processing | Built-in Rules, RapidFuzz | Understands descriptions and matches terms with column names. |
| AI Integration | OpenAI API | Understands detailed dashboard requirements. |
| Data Validation | Pydantic, jsonschema, referencing | Checks dashboard plans and generated files. |
| Power BI | PBIP, PBIR, TMDL | Generates Power BI projects, reports, and data models. |
| Power BI Languages | DAX, Power Query M | Creates calculations, data loading, and calendar tables. |
| Publishing | Microsoft Fabric REST API, Requests | Supports optional Power BI publishing. |
| Configuration | python-dotenv | Manages API keys and application settings. |
| Testing | pytest, Streamlit AppTest | Tests application features and generated reports. |

The exact package versions are available in `requirements.txt` and `requirements-dev.txt`.

---

## <u>Known Limitations</u>

Although BI Agent supports many dashboard features, some limitations currently exist:

- Power BI Desktop is required to confirm that the generated report works correctly.
- Each project supports only one report page.
- The data model contains one main table and one calendar table.
- Multiple Excel sheets are combined into one table.
- Maps, treemaps, waterfalls, histograms, and weekly-step charts are not currently supported. The application suggests the closest available chart.
- KPIs using manually written DAX display a dash (–) in the preview. Power BI calculates these values.
- The DAX validator supports common functions but may reject some unusual yet valid DAX expressions.
- Data up to approximately 4 MB when compressed is stored inside the report. Refreshing the report will not automatically read later changes in the original Excel file.
- To read updated data from disk, select **Linked CSV File** in Step 5 or export the project again.
- Reports containing more than approximately 20 visuals may run slowly on computers with limited memory.
- Minor differences in fonts and spacing may appear between the application preview and Power BI Desktop.
- OpenAI integration and publishing were tested using simulated responses rather than a real account.

---

## <u>Troubleshooting</u>

| Problem | Solution |
|---|---|
| Python was not found. | Install Python from python.org and select **Add python.exe to PATH** during installation. |
| Power BI reports that the file path is too long. | Export the project to a shorter folder, such as `C:\PBI`. |
| Dashboard visuals are empty. | Click **Refresh Now** or select **Home → Refresh** in Power BI. |
| Power BI cannot open the project. | Update Power BI Desktop to a recent version. |
| Numbers appear as text or dates are incorrect. | Check **Columns and Types** and **Reading Options** in Step 1. |

The schemas and base theme included in the `powerbi/` folder are taken from Microsoft's public repositories and are available under the MIT licence.

---

## <u>Conclusion</u>

BI Agent makes dashboard creation simple, faster, and more accessible. It combines data processing, AI-based understanding, interactive visualisation, and Power BI project generation in one application.

Users do not need advanced programming or DAX knowledge to get started. They simply upload their data, describe the dashboard they want, review the preview, and export an editable Power BI project.

**Upload your data. Describe your dashboard. Preview your insights. Export to Power BI.**

---

**Built with Python, Streamlit, Plotly, and Power BI technologies.**
